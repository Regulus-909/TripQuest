"""Run both local demo services; Ctrl-C stops owned children only."""
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent


def main():
    for port in (8000, 5173):
        with socket.socket() as sock:
            if sock.connect_ex(('127.0.0.1', port)) == 0:
                print(f'端口 {port} 已被占用。如果 Demo 已启动，请打开 http://127.0.0.1:5173 。')
                return 1
    children = []
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        children.append(subprocess.Popen([sys.executable, '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000'], cwd=ROOT / 'backend'))
        children.append(subprocess.Popen(['npm', 'run', 'dev', '--', '--host', '127.0.0.1', '--strictPort'], cwd=ROOT / 'frontend'))
        print('\nTripQuest 启动中。打开 http://127.0.0.1:5173 ，按 Ctrl-C 结束。\n', flush=True)
        while all(child.poll() is None for child in children):
            time.sleep(.5)
        return next((child.returncode for child in children if child.returncode), 0)
    except KeyboardInterrupt:
        return 0
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
        for child in children:
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()


if __name__ == '__main__':
    sys.exit(main())
