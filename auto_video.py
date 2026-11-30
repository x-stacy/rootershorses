import os
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError

from race_worker import rpc
from preview_video import render, upload


def main():
    for race_id in rpc('rooters_race_video_queue'):
        if not rpc('rooters_race_video_claim', {'p_race': race_id}):
            continue
        previous = Path.cwd()
        try:
            race = rpc('rooters_race_video_preview', {'p_race': race_id})
            with TemporaryDirectory() as folder:
                os.chdir(folder)
                try:
                    render(race)
                    upload(race)
                finally:
                    os.chdir(previous)
            rpc('rooters_race_video_finish', {'p_race': race_id, 'p_success': True})
        except Exception:
            rpc('rooters_race_video_finish', {'p_race': race_id, 'p_success': False})
            raise


if __name__ == '__main__':
    try:
        main()
    except HTTPError as error:
        print(f'Supabase HTTP {error.code}: {error.read().decode()[:1000]}', flush=True)
        raise
