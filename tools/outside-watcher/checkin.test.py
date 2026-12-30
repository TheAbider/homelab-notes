#!/usr/bin/env python3
"""The test of checkin.sh: python3 checkin.test.py [path of the script]. Needs sh and curl; talks to itself only."""
import atexit
import http.server
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(HERE, 'checkin.sh')
WORK = tempfile.mkdtemp(prefix='checkin-test-')
atexit.register(shutil.rmtree, WORK, True)
KEY = os.path.join(WORK, 'header')
with open(KEY, 'w', newline='\n') as f:
    f.write('Authorization: Bearer made-up-for-this-test\n')
failed = 0
answer = (200, '')
got = {}


def ok(name, test):
    global failed
    try:
        good = bool(test())
    except Exception as e:
        good = False
        print(f'     {type(e).__name__}: {e}')
    failed += not good
    print(('ok   ' if good else 'FAIL ') + name)


class Fake(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get('Content-Length', 0))).decode()
        got.update(path=self.path, key=self.headers.get('Authorization'), form=urllib.parse.parse_qs(body))
        self.send_response(answer[0])
        self.end_headers()
        self.wfile.write(answer[1].encode())

    def log_message(self, *a):
        pass


server = http.server.HTTPServer(('127.0.0.1', 0), Fake)
threading.Thread(target=server.serve_forever, daemon=True).start()
URL = f'http://127.0.0.1:{server.server_port}/beat/vps-east'


def run(status, text, url=URL, **env):
    global answer
    answer = (status, text)
    got.clear()
    p = subprocess.run(['sh', SCRIPT], env={'PATH': os.environ['PATH'], 'URL': url, 'HEADER': KEY, **env},
                       capture_output=True, text=True, timeout=60)
    return p.returncode, p.stdout + p.stderr


GOOD = 'ok\nstored=1\ncron_age_s=120\ntelegram=ok\nquiet_until=0\n'
code, said = run(200, GOOD)
ok('all well: silent, status 0', lambda: code == 0 and said == '')
ok('  the key went along, and that Telegram works here', lambda: got['key'] == 'Bearer made-up-for-this-test' and got['form'] == {'tg': ['ok']} and got['path'] == '/beat/vps-east')
WHY = 'failing since 2026-01-31 12:00 UTC: HTTP 401 & more'
run(200, GOOD, TG=WHY)
ok('  what it says of its own Telegram arrives as it is', lambda: got['form'] == {'tg': [WHY]})
code, said = run(200, '<html>\nError 1027\n</html>')
ok('a page with a 200 is no check-in', lambda: code == 1 and said == 'the check-in failed: <html> Error 1027 </html>\n')
code, said = run(404, 'Not found')
ok('a refused key is said', lambda: code == 1 and said == 'the check-in failed: Not found\n')
code, said = run(200, GOOD, url='http://127.0.0.1:1/beat/x')
ok('nobody there is said', lambda: code == 1 and said.startswith('the check-in failed: curl: (7)') and said.count('\n') == 1)
code, said = run(200, GOOD.replace('=120', '=1801'))
ok('a watcher that stopped is said', lambda: code == 1 and said == "the watcher itself hasn't run for 1801 seconds\n")
code, said = run(200, GOOD.replace('=120', '=1800'))
ok('  half an hour is still fine', lambda: code == 0 and said == '')
code, said = run(200, 'ok\ntelegram=ok\n')
ok('  an answer without that number is not', lambda: code == 1 and 'unknown number' in said)
code, said = run(200, GOOD.replace('telegram=ok', 'telegram=failing since 2026-01-31 12:00 UTC: HTTP 401'))
ok('a watcher that cannot write is said, with its reason', lambda: code == 1 and said == "the watcher can't write to Telegram: failing since 2026-01-31 12:00 UTC: HTTP 401\n")
sys.exit(1 if failed else 0)
