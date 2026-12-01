import base64
import json
import math
import os
import subprocess
import sys
from pathlib import Path
from urllib.request import Request, urlopen

import numpy as np
from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parent
assets = root / 'horse-assets'

def load_race():
    if len(sys.argv) > 1:
        return json.loads(Path(sys.argv[1]).read_text())
    key = os.environ['SUPABASE_SERVICE_ROLE_KEY']
    url = os.environ['SUPABASE_URL'].rstrip('/') + '/rest/v1/rpc/rooters_race_video_preview'
    req = Request(url, json.dumps({'p_race': int(os.environ.get('RACE_ID', '1'))}).encode(), {'apikey': key, 'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
    with urlopen(req, timeout=120) as response:
        return json.load(response)

def audio(race, length):
    rate = 24000
    mix = np.zeros(math.ceil(length * rate), dtype=np.float32)
    clips = {}
    def add(name, t, volume=.65):
        if name not in clips:
            file = assets / ('Fanfare(1).mp3' if name == 'Fanfare' else name + '.wav')
            raw = subprocess.check_output(['ffmpeg','-v','error','-i',str(file),'-f','f32le','-ac','1','-ar',str(rate),'-'])
            clips[name] = np.frombuffer(raw, dtype=np.float32)
        start = int(t * rate)
        clip = clips[name][:max(0, len(mix)-start)]
        mix[start:start+len(clip)] += clip * volume
    for t in range(3):
        add('Countdown', t)
    add('Go', 3)
    duration = race['duration_ms']/1000
    walls = race['course']['walls']
    frames = race['replay']['frames']
    interval = race['replay']['interval_ms']/1000
    if any(w['type']=='gate' for w in walls):
        for i in range(1, math.ceil(duration/2.5)):
            add('GateOpen' if i%2 else 'GateClose', 3+i*2.5)
    for i in range(1,len(frames)):
        if any(w['type']=='break' and frames[i-1][18+j]>0 and frames[i][18+j]==0 for j,w in enumerate(walls)):
            add('Break',3+min(duration,i*interval))
    for i, frame in enumerate(frames):
        index = 18 + len(walls)
        bits = frame[index] if len(frame) > index else 0
        if bits & 1:
            add('WallBump', 3 + min(duration, i * interval), .18)
        if bits & 2:
            add('HorseBump', 3 + min(duration, i * interval), .25)
    if race['planned_winner']:

        add('Fanfare',3+duration)
    np.clip(mix,-1,1,out=mix)
    mix.tofile('preview-audio.raw')

def render(race):
    length = 3 + race['duration_ms']/1000 + 15
    count = math.ceil(length*30)
    audio(race,count/30)
    command = ['ffmpeg','-y','-v','error','-f','image2pipe','-framerate','30','-vcodec','png','-i','-','-f','f32le','-ar','24000','-ac','1','-i','preview-audio.raw','-c:v','libx264','-preset','veryfast','-crf','20','-pix_fmt','yuv420p','-c:a','aac','-b:a','64k','-movflags','+faststart','-shortest','race-preview.mp4']
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH'),args=['--no-sandbox','--allow-file-access-from-files'])
        page=browser.new_page()
        html = (root/'video-render.html').read_text()
        html = html.replace('<script src="horse-assets/roster.js?v=1"></script>', '<script>'+ (root/'horse-assets'/'roster.js').read_text() +'</script>')
        for asset in assets.glob('*.png'):
            html = html.replace('horse-assets/' + asset.name, 'data:image/png;base64,' + base64.b64encode(asset.read_bytes()).decode())
        page.set_content(html)
        page.evaluate('r=>loadRace(r)',race)
        proc=subprocess.Popen(command,stdin=subprocess.PIPE)
        try:
            for start in range(0,count,30):
                batch=page.evaluate('([s,n])=>renderBatch(s,n)',[start,min(30,count-start)])
                for frame in batch:
                    proc.stdin.write(base64.b64decode(frame))
            proc.stdin.close()
            if proc.wait():
                raise RuntimeError('FFmpeg failed')
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            browser.close()
    Path('preview-audio.raw').unlink(missing_ok=True)

def upload(race):
    file=Path('race-preview.mp4')
    limit=19*1024*1024
    files=[file]
    if file.stat().st_size>limit:
        subprocess.run(['ffmpeg','-y','-v','error','-i',str(file),'-c:v','libx264','-preset','veryfast','-b:v','350k','-maxrate','450k','-bufsize','900k','-force_key_frames','expr:gte(t,n_forced*240)','-c:a','aac','-b:a','48k','-f','segment','-segment_time','240','-reset_timestamps','1','preview-part-%03d.mp4'],check=True)
        files=sorted(Path('.').glob('preview-part-*.mp4'))
    if any(f.stat().st_size>limit for f in files):
        raise RuntimeError('Video segment exceeds upload target')
    url=os.environ['DISCORD_WEBHOOK_URL']
    for i,f in enumerate(files):
        payload={'content':f"Race #{race['id']:03d}" + (f' ({i+1}/{len(files)})' if len(files)>1 else ''),'allowed_mentions':{'parse':[]}}
        subprocess.run(['curl','--fail','--silent','--show-error','--output','/dev/null','--max-time','180','-F','payload_json='+json.dumps(payload),'-F',f'files[0]=@{f};type=video/mp4',url+('&' if '?' in url else '?')+'wait=true'],check=True)
        print(f'Uploaded part {i+1}/{len(files)}',flush=True)

if __name__=='__main__':
    race=load_race()
    render(race)
    if len(sys.argv)==1:
        upload(race)
