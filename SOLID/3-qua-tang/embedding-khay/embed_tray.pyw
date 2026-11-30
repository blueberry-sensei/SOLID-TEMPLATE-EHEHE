"""SOLID Embedding — icon khay hệ thống bật / tắt máy chủ embedding bge-m3 cho kho bài học SOLID.

Máy chủ: `ollama serve` nghe ở 127.0.0.1:2019 (API kiểu OpenAI `/v1/embeddings`, model `bge-m3`) — đúng địa chỉ mọi project SOLID trên máy
khai trong `workbench-pool/config.json`. Tự chạy cùng Windows qua shortcut trong thư mục Startup; mở lên là bật luôn.
Icon xanh = đang bật, xám = đang tắt, cam = đang khởi động. Menu: Bật / Tắt / Kiểm tra / Mở log / Thoát.
Nhật ký: %LOCALAPPDATA%\\SolidEmbed\\embed.log
"""
import json
import os
import shutil
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

import pystray
from PIL import Image, ImageDraw

HOST = '127.0.0.1:2019'
MODEL = 'bge-m3'
HOME = Path(os.environ['LOCALAPPDATA']) / 'SolidEmbed'
LOG = HOME / 'embed.log'
NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW: không bật cửa sổ console đen


def ollama_exe():
    for p in (shutil.which('ollama'), Path(os.environ['LOCALAPPDATA']) / 'Programs' / 'Ollama' / 'ollama.exe'):
        if p and Path(p).exists():
            return str(p)
    return None


def log(msg):
    with open(LOG, 'a', encoding='utf-8') as fh:
        fh.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}\n")


def icon_image(color):
    img = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((4, 4, 60, 60), fill=color)
    d.text((21, 13), 'E', fill='white', font_size=34)
    return img


GREEN, GRAY, ORANGE = (34, 160, 90, 255), (120, 120, 120, 255), (230, 140, 30, 255)


class Server:
    def __init__(self):
        self.proc = None
        self.state = 'off'  # off | starting | on
        self.lock = threading.Lock()

    def healthy(self):
        try:
            with urllib.request.urlopen(f'http://{HOST}/api/version', timeout=2) as r:
                return r.status == 200
        except OSError:
            return False

    def embed_ok(self):
        body = json.dumps({'model': MODEL, 'input': ['kiểm tra']}).encode()
        req = urllib.request.Request(f'http://{HOST}/v1/embeddings', data=body, headers={'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return len(json.load(r)['data'][0]['embedding'])
        except (OSError, ValueError, KeyError, IndexError):
            return 0

    def start(self):
        with self.lock:
            if self.proc and self.proc.poll() is None:
                return
            exe = ollama_exe()
            if not exe:
                log('không thấy ollama.exe — cài lại Ollama')
                self.state = 'off'
                return
            if self.healthy():  # đã có máy chủ khác nghe cổng này (vd lần chạy trước còn sống): dùng luôn
                self.state = 'on'
                return
            env = {**os.environ, 'OLLAMA_HOST': HOST, 'OLLAMA_KEEP_ALIVE': '30m'}
            self.state = 'starting'
            self.proc = subprocess.Popen([exe, 'serve'], env=env, creationflags=NO_WINDOW,
                                         stdout=open(HOME / 'ollama-serve.log', 'a', encoding='utf-8'), stderr=subprocess.STDOUT)
            log(f'bật ollama serve pid={self.proc.pid}')
        for _ in range(60):
            if self.healthy():
                self.state = 'on'
                return
            time.sleep(1)
        log('ollama serve không lên sau 60 giây')
        self.stop()

    def stop(self):
        with self.lock:
            if self.proc and self.proc.poll() is None:
                subprocess.run(['taskkill', '/PID', str(self.proc.pid), '/T', '/F'], creationflags=NO_WINDOW, capture_output=True)
                log(f'tắt ollama serve pid={self.proc.pid}')
            self.proc = None
            self.state = 'off'


srv = Server()


def refresh(icon):
    color = {'on': GREEN, 'starting': ORANGE}.get(srv.state, GRAY)
    icon.icon = icon_image(color)
    icon.title = {'on': f'SOLID Embedding: đang bật ({MODEL} · {HOST})', 'starting': 'SOLID Embedding: đang khởi động…'}.get(srv.state, 'SOLID Embedding: đang tắt')
    icon.update_menu()


def turn_on(icon, _=None):
    def run():
        try:
            srv.start()
            log(f'trạng thái sau khi bật: {srv.state}')
            refresh(icon)
        except Exception:
            import traceback
            log('lỗi khi bật:\n' + traceback.format_exc())
    srv.state = 'starting'
    refresh(icon)
    threading.Thread(target=run, daemon=True).start()


def turn_off(icon, _=None):
    srv.stop()
    refresh(icon)


def check(icon, _=None):
    def run():
        dims = srv.embed_ok() if srv.state == 'on' else 0
        icon.notify(f'bge-m3 trả lời được ({dims} chiều).' if dims else 'Không lấy được embedding. Bật lên rồi thử lại, hoặc mở log.', 'SOLID Embedding')
    threading.Thread(target=run, daemon=True).start()


def quit_app(icon, _=None):
    srv.stop()
    icon.stop()


def watchdog(icon):
    while True:  # máy chủ chết ngang (crash, bị kill) thì icon phải chuyển xám, không nói dối
        time.sleep(5)
        if srv.state == 'on' and not srv.healthy():
            log('máy chủ không còn trả lời')
            srv.stop()
            refresh(icon)


def main():
    HOME.mkdir(parents=True, exist_ok=True)
    menu = pystray.Menu(
        pystray.MenuItem(lambda _: {'on': '● Đang bật', 'starting': '◐ Đang khởi động…'}.get(srv.state, '○ Đang tắt'), None, enabled=False),
        pystray.MenuItem('Bật', turn_on, enabled=lambda _: srv.state == 'off', default=True),
        pystray.MenuItem('Tắt', turn_off, enabled=lambda _: srv.state != 'off'),
        pystray.MenuItem('Kiểm tra', check),
        pystray.MenuItem('Mở log', lambda *_: os.startfile(LOG) if LOG.exists() else None),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem('Thoát', quit_app),
    )
    icon = pystray.Icon('solid-embed', icon_image(GRAY), 'SOLID Embedding', menu)

    def setup(ic):
        ic.visible = True
        turn_on(ic)
        threading.Thread(target=watchdog, args=(ic,), daemon=True).start()
    icon.run(setup)


if __name__ == '__main__':
    main()
