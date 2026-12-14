"""Render-only protected demo, always using a separate synthetic SQLite database."""
import os
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from app import initialize, make_server

def main():
    key=os.environ.get('MONTAZH_DEMO_ACCESS_KEY','')
    origin=os.environ.get('RENDER_EXTERNAL_URL','').rstrip('/')
    parsed=urlsplit(origin)
    if not key.isascii() or not 32<=len(key)<=256 or any(not 33<=ord(c)<=126 for c in key):
        raise SystemExit('Configure the generated demo access key before starting.')
    if parsed.scheme!='https' or not parsed.hostname or parsed.path or parsed.username or parsed.query or parsed.fragment:
        raise SystemExit('An external HTTPS URL is required for the hosted demo.')
    path=Path(tempfile.gettempdir())/'montazh-plan-render-demo'/'crm.sqlite3'
    path.parent.mkdir(parents=True,exist_ok=True)
    initialize(path)
    with make_server(path,int(os.environ.get('PORT','10000')),host='0.0.0.0',
                     demo_key=key,public_origin=origin) as server:
        server.serve_forever()

if __name__=='__main__':
    main()
