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
    def add(name, t, volume=.65, pitch=1):
        if name not in clips:
            file = assets / ('Fanfare(1).mp3' if name == 'Fanfare' else name + '.wav')
            raw = subprocess.check_output(['ffmpeg','-v','error','-i',str(file),'-f','f32le','-ac','1','-ar',str(rate),'-'])
            clips[name] = np.frombuffer(raw, dtype=np.float32)
        start = int(t * rate)
        clip = clips[name]
        if pitch != 1:
            clip = np.interp(np.arange(0, len(clip), pitch), np.arange(len(clip)), clip)
        clip = clip[:max(0, len(mix)-start)]
        mix[start:start+len(clip)] += clip * volume
    for t in range(3):
        add('Countdown', t)
    add('Go', 3)
    duration = race['duration_ms']/1000
    walls = race['course']['walls']
    frames = race['replay']['frames']
    interval = race['replay']['interval_ms']/1000
    priority = [(0, 'Countdown'), (1, 'Countdown'), (2, 'Countdown'), (3, 'Go')]
    if any(w['type']=='gate' for w in walls):
        for i in range(1, math.ceil(duration/2.5)):
            priority.append((3+i*2.5, 'GateOpen' if i%2 else 'GateClose'))
    for i in range(1,len(frames)):
        if any(w['type']=='break' and frames[i-1][18+j]>0 and frames[i][18+j]==0 for j,w in enumerate(walls)):
            priority.append((3+min(duration,i*interval), 'Break'))
    if race['planned_winner']:
        priority.append((3+duration, 'Fanfare'))
    for t, name in priority[4:]:
        add(name,t)
    windows = sorted((t, t+max(.25,len(clips[name])/rate)) for t,name in priority)
    rules = {1: ('WallBump', .15, .3, .286009, .20), 2: ('HorseBump', .30, .4, .469229, .05)}
    last = {1: -math.inf, 2: -math.inf}
    last_bump = -math.inf
    blocked_until = -math.inf
    window = 0
    rng = np.random.default_rng(int(race.get('id',0)))
    for i, frame in enumerate(frames):
        t = 3+i*interval
        if t >= 3+duration:
            break
        while window < len(windows) and windows[window][0] <= t:
            blocked_until = max(blocked_until,windows[window][1])
            window += 1
        index = 18 + len(walls)
        bits = frame[index] if len(frame) > index else 0
        kind = 2 if bits & 2 else 1 if bits & 1 else 0
        if not kind or t < blocked_until or t-last_bump < .15-1e-8:
            continue
        name, volume, cooldown, clip_duration, variation = rules[kind]
        pitch = 1+rng.uniform(-variation,variation)
        if t-last[kind] < max(cooldown,clip_duration/(1-variation))-1e-8:
            continue
        if window < len(windows) and t+clip_duration/pitch > windows[window][0]:
            continue
        add(name,t,volume,pitch)
        last[kind] = last_bump = t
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
