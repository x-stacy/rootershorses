import base64
import json
import os
import re
import uuid
from datetime import datetime, timezone
from urllib.request import Request, urlopen

from playwright.sync_api import sync_playwright
from race_worker import rpc, root

ROLE = '1504303379328012348'


def preview(race):
    assets = root / 'horse-assets'
    roster = (assets / 'roster.js').read_text()
    html = (root / 'video-render.html').read_text()
    html = html.replace('<script src="horse-assets/roster.js?v=1"></script>', '<script>' + roster + '</script>')
    for asset in assets.glob('*.png'):
        html = html.replace('horse-assets/' + asset.name, 'data:image/png;base64,' + base64.b64encode(asset.read_bytes()).decode())
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH'), args=['--no-sandbox'])
        page = browser.new_page()
        page.set_content(html)
        image, names = page.evaluate('''async r => {
            await window.loadRace(r);
            phase='waiting'; time=0; winner=null;
            const f=r.frame;
            horses.forEach((h,i)=>{h.x=f[i*3];h.y=f[i*3+1];h.vx=f[i*3+2]?-1:1});
            walls.forEach((w,i)=>w.hits=f[18+i]??w.hits);
            draw();
            return [canvas.toDataURL('image/png').split(',')[1],horses.map(h=>displayName(h.name))];
        }''', race)
        browser.close()
    return base64.b64decode(image), names


def payload(race, names):
    remaining = (datetime.fromisoformat(race['locks_at']) - datetime.now(timezone.utc)).total_seconds()
    minutes = max(1, min(15, int((remaining + 59) // 60)))
    names = [re.sub(r'([\\`*_~|<>])', r'\\\1', name).replace('\n', ' ') for name in names]
    content = f'<@&{ROLE}>\n**Race #{race["id"]:03d} | {race["course_type"].upper()}**\n\nBetting closes in {minutes} minute{"s" if minutes != 1 else ""}.\n\n**Contestants**\n' + '\n'.join(names) + '\n\nhttps://rootersring.neocities.org/horses.html'
    return {'content': content, 'allowed_mentions': {'parse': [], 'roles': [ROLE]}, 'attachments': [{'id': 0, 'filename': 'course.png'}]}


def upload(image, message):
    boundary = uuid.uuid4().hex
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="payload_json"\r\nContent-Type: application/json\r\n\r\n'.encode() + json.dumps(message).encode() + f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="files[0]"; filename="course.png"\r\nContent-Type: image/png\r\n\r\n'.encode() + image + f'\r\n--{boundary}--\r\n'.encode())
    url = os.environ['DISCORD_WEBHOOK_URL']
    req = Request(url + ('&' if '?' in url else '?') + 'wait=true', body, {'Content-Type': 'multipart/form-data; boundary=' + boundary, 'User-Agent': 'RootersRace/1.0'})
    with urlopen(req, timeout=60) as response:
        if not json.load(response).get('id'):
            raise RuntimeError('Discord message not confirmed')


def main():
    for race_id in rpc('rooters_race_announcement_queue'):
        race = rpc('rooters_race_announcement_claim', {'p_race': race_id})
        if not race:
            continue
        try:
            image, names = preview(race)
            if datetime.now(timezone.utc) >= datetime.fromisoformat(race['locks_at']):
                raise RuntimeError('Announcement window expired')
            upload(image, payload(race, names))
        except Exception as error:
            rpc('rooters_race_announcement_finish', {'p_race': race_id, 'p_success': False})
            print(f'Race {race_id} announcement failed: {type(error).__name__}', flush=True)
            raise SystemExit(1) from None
        rpc('rooters_race_announcement_finish', {'p_race': race_id, 'p_success': True})
        print(f'Race {race_id} announcement posted.', flush=True)


if __name__ == '__main__':
    main()
