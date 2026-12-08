import argparse
import json
import subprocess
import sys
import tempfile
import time
import webbrowser
from pathlib import Path
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / '.venv/Scripts/python.exe'
SUQINGDONG = 'suqingdong/nsfc/9185e4af8ebcc98dbc33d487be44c823015668ea'
UPSTREAM_FILES = {
    'tsai-fund/natural-2017-09-26.csv.zip': 'Tsai1993/Fund/174f43ac3311d2fdf20e69141f0467b00b4c5fdd/natural-2017-09-26.csv.zip',
    'suqingdong-nsfc/examples/C0501.2019.xlsx': f'{SUQINGDONG}/examples/C0501.2019.xlsx',
    'nsfc-dms/backend/models.py': 'xunge/NSFC-DMS/3880371b7c6db9087062d3015130c6a77d729771/backend/models.py',
    'nsfc-disam/export_json.py': 'jiyuzhang-glitch/NSFC-disam/13b9544f94f49a8bbc63e3e4d426db81ee98fac8/export_json.py',
}


def run(*arguments):
    subprocess.run(arguments, cwd=ROOT, check=True)


def download(url, destination):
    if destination.is_file():
        return
    print(f'Downloading {destination.name}', flush=True)
    for attempt in range(3):
        try:
            with urlopen(url, timeout=15) as response:
                content = response.read()
            break
        except OSError:
            if attempt == 2:
                raise
            time.sleep(1)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as staging:
        staging_path = Path(staging.name)
        try:
            staging.write(content)
        except OSError:
            staging.close()
            staging_path.unlink(missing_ok=True)
            raise
    try:
        staging_path.replace(destination)
    finally:
        staging_path.unlink(missing_ok=True)


def setup():
    upstream_root = ROOT / 'upstreams'
    for path, origin in UPSTREAM_FILES.items():
        download(f'https://raw.githubusercontent.com/{origin}', upstream_root / path)
    original_cli = upstream_root / 'suqingdong-nsfc'
    if not (original_cli / 'setup.py').is_file():
        original_cli = upstream_root / 'suqingdong-nsfc-source.zip'
        owner, repo, revision = SUQINGDONG.split('/')
        download(f'https://codeload.github.com/{owner}/{repo}/zip/{revision}', original_cli)
    if not RUNTIME.is_file():
        run(sys.executable, '-m', 'venv', ROOT / '.venv')
    run(RUNTIME, '-m', 'pip', '--disable-pip-version-check', 'install', '-r', 'requirements.txt', original_cli)
    for command in ('seed', 'seed-example', 'dms-init'):
        run(RUNTIME, '-X', 'utf8', 'workbench.py', command)


def service_ready(address):
    try:
        with urlopen(f'{address}api/health', timeout=1) as response:
            health = json.load(response)
            return isinstance(health, dict) and health.get('app') == 'nsfc-workbench' and health.get('status') == 'ok'
    except (OSError, ValueError):
        return False


def launch(port, browser=True):
    address = f'http://127.0.0.1:{port}/'
    if not service_ready(address):
        if not RUNTIME.is_file():
            raise RuntimeError('Run the installer first.')
        storage = ROOT / 'data'
        storage.mkdir(exist_ok=True)
        with (storage / 'server-out.log').open('ab') as log, (storage / 'server-error.log').open('ab') as errors:
            process = subprocess.Popen([RUNTIME, '-X', 'utf8', 'workbench.py', 'serve', '--port', str(port)],
                                       cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=errors,
                                       creationflags=subprocess.CREATE_NO_WINDOW)
        deadline = time.monotonic() + 12
        while not service_ready(address):
            if process.poll() is not None or time.monotonic() >= deadline:
                raise RuntimeError('Workbench service did not start. Check data/server-error.log.')
            time.sleep(.25)
    print(address)
    if browser:
        webbrowser.open(address)


def main():
    parser = argparse.ArgumentParser(description='Install or open the Windows NSFC workbench.')
    actions = parser.add_subparsers(dest='action', required=True)
    actions.add_parser('setup')
    opener = actions.add_parser('open')
    opener.add_argument('--port', type=int, default=8765)
    opener.add_argument('--no-browser', action='store_true')
    args = parser.parse_args()
    try:
        if args.action == 'setup':
            setup()
        else:
            launch(args.port, browser=not args.no_browser)
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
