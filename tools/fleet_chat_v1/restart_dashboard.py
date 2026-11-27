#!/usr/bin/env python3
"""Restart only this lab's Dashboard server on local port 8080."""
import fcntl
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SERVER = ROOT / 'dashboard/server.py'
LOGS = ROOT / 'dashboard/logs'


def health():
    request = urllib.request.Request('http://127.0.0.1:8080/api/chat', data=b'{"op":"health"}',
                                     headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            return json.load(response)
    except Exception:
        return {}


def open_port():
    with socket.socket() as sock:
        sock.settimeout(.2)
        return sock.connect_ex(('127.0.0.1', 8080)) == 0


def servers():
    result = []
    for item in Path('/proc').iterdir():
        if not item.name.isdigit() or int(item.name) == os.getpid():
            continue
        try:
            args = [a.decode() for a in (item/'cmdline').read_bytes().split(b'\0') if a]
            cwd = Path(os.readlink(item/'cwd'))
            if not args or 'python' not in Path(args[0]).name.lower():
                continue
            match = False
            for argument in args[1:3]:
                path = Path(argument)
                if not path.is_absolute():path = cwd/path
                if path.resolve() == SERVER.resolve():match = True
            if not match:continue
            port = 8080
            if '--port' in args:port = int(args[args.index('--port')+1])
            for argument in args:
                if argument.startswith('--port='):port = int(argument.split('=',1)[1])
            if port == 8080:
                stat = (item/'stat').read_text().rsplit(')',1)[1].split()
                result.append((int(item.name), stat[19]))
        except (OSError, ValueError, IndexError):
            pass
    return result


def main():
    (LOGS/'chat').mkdir(parents=True,exist_ok=True)
    with (LOGS/'chat/agent.lock').open('a+') as reservation:
        try:fcntl.flock(reservation,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('龍蝦仍在處理訊息，請等回覆完成再重新啟動')
        found = servers()
        if open_port() and not found:
            raise ValueError('8080 被其他或無法驗證的服務占用，未停止任何程序')
        for pid,ticks in found:
            try:
                current=Path(f'/proc/{pid}/stat').read_text().rsplit(')',1)[1].split()
                if current[19] == ticks:os.kill(pid,signal.SIGTERM)
            except OSError:pass
        deadline=time.monotonic()+8
        while time.monotonic()<deadline:
            if not servers() and not open_port():
                break
            time.sleep(.15)
        if open_port():
            if health().get('capabilities_revision') == 'fleet_chat_v1':
                print(json.dumps({'ok':True,'status':'running','url':'http://127.0.0.1:8080/chat.html'},ensure_ascii=False))
                return
            raise ValueError('既有服務尚未結束，未啟動第二份伺服器')
        env={**os.environ,'OPENCLAW_MOOS_LAB_ROOT':str(ROOT)}
        log_path=LOGS/'web_server_launcher.log'
        with log_path.open('ab',buffering=0) as log:
            process=subprocess.Popen([sys.executable,str(SERVER),'--host','127.0.0.1','--port','8080'],
                cwd=ROOT,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                start_new_session=True,close_fds=True)
        deadline=time.monotonic()+12
        while time.monotonic()<deadline:
            report=health()
            if report.get('capabilities_revision') == 'fleet_chat_v1':
                print(json.dumps({'ok':True,'status':'running','pid':process.pid,
                    'capabilities_revision':'fleet_chat_v1','openclaw_available':report.get('available'),
                    'url':'http://127.0.0.1:8080/chat.html'},ensure_ascii=False,indent=2))
                return
            if process.poll() is not None:break
            time.sleep(.2)
        raise ValueError('新伺服器未確認就緒，請查看 '+str(log_path))


if __name__ == '__main__':
    try:main()
    except Exception as exc:
        print(json.dumps({'ok':False,'error':str(exc)},ensure_ascii=False))
        raise SystemExit(1)
