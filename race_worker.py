import base64
import json
import os
import secrets
from pathlib import Path
from urllib.request import Request, urlopen
from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parent

def rpc(name, data=None):
    url = os.environ['SUPABASE_URL'].rstrip('/') + '/rest/v1/rpc/' + name
    key = os.environ['SUPABASE_SERVICE_ROLE_KEY']
    request = Request(url, json.dumps(data or {}).encode(), {'apikey': key, 'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
    with urlopen(request, timeout=120) as response:
        raw = response.read()
        return json.loads(raw) if raw else None

def generate(layout_seed, physics_seed, overrides=None):
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH'), args=['--no-sandbox'])
        page = browser.new_page()
        html = (root / 'race-engine.html').read_text()
        html = html.replace('<script src="horse-assets/roster.js?v=1"></script>', '<script>'+ (root/'horse-assets'/'roster.js').read_text() +'</script>')
        for asset in (root / 'horse-assets').glob('*.png'):
            html = html.replace('horse-assets/' + asset.name, 'data:image/png;base64,' + base64.b64encode(asset.read_bytes()).decode())
        page.set_content(html)
        course = page.evaluate('([a,b,c])=>window.prepareRace(a,b,c)', [layout_seed, physics_seed, overrides or {}])
        result = page.evaluate('()=>window.simulateRace()')
        browser.close()
        return course, result

def main():
    if os.environ.get('LOCAL_TEST') == '1':
        course, result = generate(12345, 54321)
        assert len(set(course['contestants'])) == 6
        assert result['winner'] in course['contestants'] or result['duration'] == 4800000
        print('Local simulation passed:', course['type'], result['duration'], len(result['replay']['frames']))
        return
    schedule = rpc('rooters_race_worker_schedule')
    if schedule.get('has_replay'):
        print('Race already prepared.')
        return
    if schedule.get('id'):
        raise RuntimeError('Existing race has no replay. Do not overwrite it; inspect in Supabase.')
    layout_seed, physics_seed = secrets.randbits(32), secrets.randbits(32)
    overrides = rpc('rooters_admin_worker_override', {'p_start': schedule['starts_at']})
    course, result = generate(layout_seed, physics_seed, overrides)
    race_id = rpc('rooters_race_worker_create', {'p_start': schedule['starts_at'], 'p_lock': schedule['locks_at'], 'p_horses': course['contestants'], 'p_type': course['type'], 'p_course': course['course'], 'p_seed': f'{layout_seed}:{physics_seed}', 'p_version': 'rooters-v6-worker-2'})
    rpc('rooters_race_worker_result', {'p_race': race_id, 'p_winner': result['winner'], 'p_duration': result['duration'], 'p_replay': result['replay']})
    print(f'Race {race_id} prepared successfully. Result remains private.')

if __name__ == '__main__':
    main()
