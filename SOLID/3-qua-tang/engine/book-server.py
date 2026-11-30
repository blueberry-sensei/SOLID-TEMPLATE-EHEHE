#!/usr/bin/env python3
"""Nút "OK rồi" của biên bản: người dùng bấm trên trang biên bản là đóng việc luôn, không chạy QC.

    trang biên bản (file:// hoặc http) ──POST http://127.0.0.1:<BOOK_SERVER_PORT>/api/accept {slug}──► file này
        → tìm phiên đã giao biên bản đó, GOAL → COMPLETED ("user bấm OK rồi"), dựng lại biên bản + sổ

- Chỉ người dùng bấm: request đến từ tiến trình nằm trong sandbox bwrap (agent bị nhốt, trình duyệt mà agent điều khiển) bị từ chối.
  Dự án cho agent chạy trong sandbox khác (container, firejail…) thì sửa `is_sandboxed` cho đúng loại sandbox đó.
- Không phục vụ file nào: mạng loopback thì mọi tiến trình trên máy đều gọi được.
- Chạy nền: `python3 .solid/book-server.py` (vd systemd user, xem .solid/README.md).
"""
import json
import os
import re
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ENGINE = Path(__file__).resolve().parent
ROOT = ENGINE.parent
sys.path.insert(0, str(ENGINE))
ACCEPTABLE = ('USER_REVIEWING', 'QC_VALIDATION')


# Windows: không có bwrap. Agent (Claude Code, Codex, AGY) và trình duyệt nó điều khiển (Playwright / Chrome MCP) đều là hậu duệ của tiến trình
# agent hoặc trình thông dịch script; trình duyệt của anh thì không (cha là explorer / app desktop). Gặp một tổ tiên trong danh sách này là từ chối.
AGENT_PROCS = {'claude.exe', 'codex.exe', 'agy.exe', 'antigravity.exe', 'node.exe', 'python.exe', 'pythonw.exe', 'py.exe', 'bash.exe', 'sh.exe',
               'powershell.exe', 'pwsh.exe', 'cmd.exe', 'wsl.exe', 'curl.exe', 'opencode.exe', 'deno.exe', 'bun.exe'}


def win_processes():
    """{pid: (tên, pid cha)} của mọi tiến trình, đọc qua CIM."""
    out = subprocess.run(['powershell', '-NoProfile', '-Command',
                          'Get-CimInstance Win32_Process | ForEach-Object { "$($_.ProcessId)`t$($_.ParentProcessId)`t$($_.Name)" }'],
                         capture_output=True, text=True, timeout=20).stdout
    procs = {}
    for line in out.splitlines():
        parts = line.split('\t')
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit():
            procs[int(parts[0])] = (parts[2].strip().lower(), int(parts[1]))
    return procs


def is_sandboxed(pid):
    """Tiến trình (hoặc tổ tiên của nó) là agent / trình duyệt agent điều khiển, không phải anh."""
    if os.name == 'nt':
        procs, seen = win_processes(), set()
        if pid not in procs:
            return True  # không đọc được dòng dõi thì không tin
        while pid in procs and pid not in seen and pid > 4:
            seen.add(pid)
            name, parent = procs[pid]
            if name in AGENT_PROCS:
                return True
            pid = parent
        return False
    while pid > 1:
        try:
            if Path(f'/proc/{pid}/comm').read_text().strip() == 'bwrap':
                return True
            pid = int(Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            return True  # không đọc được dòng dõi thì không tin
    return False


def peer_pids(client_port, server_port):
    """pid giữ đầu kia của kết nối loopback (ss thấy tiến trình cùng user; Windows: netstat -ano)."""
    if os.name == 'nt':
        out = subprocess.run(['netstat', '-ano', '-p', 'TCP'], capture_output=True, text=True, timeout=10).stdout
        pids = []
        for line in out.splitlines():
            cols = line.split()
            if len(cols) == 5 and cols[1].endswith(f':{client_port}') and cols[2].endswith(f':{server_port}') and cols[4].isdigit():
                pids.append(int(cols[4]))
        return pids
    out = subprocess.run(['ss', '-Htnp', 'state', 'established', f'( sport = :{client_port} and dport = :{server_port} )'],
                         capture_output=True, text=True, timeout=5).stdout
    return [int(p) for p in re.findall(r'pid=(\d+)', out)]


def accept(slug):
    """Chạy trong tiến trình con (engine đọc lại trạng thái mới nhất). In JSON kết quả."""
    from lib import pool, report
    for d in sorted((pool.POOL / 'sessions').iterdir()) if (pool.POOL / 'sessions').exists() else []:
        goal = pool.read_json(d / 'goal.json')
        if not goal:
            continue
        reports = goal.get('reports') or [x.strip() for x in str((goal.get('ship') or {}).get('report') or '').split(',')]
        if slug not in reports:
            continue
        if goal['status'] not in ACCEPTABLE:
            label = report.STATUS.get(goal['status'], (goal['status'], ''))[0]
            return {'ok': False, 'message': f'Việc này đang ở trạng thái "{label}", không đóng bằng nút được.'}
        sess = pool.Session(d)
        sess.move('COMPLETED', 'user bấm "OK rồi" trên biên bản: đóng việc, không chạy QC')
        trash = [t['what'] for t in sess.open_trash()]
        if trash:
            sess.log('Đóng bằng nút "OK rồi" khi còn đồ thử chưa dọn: ' + '; '.join(trash), nxt='dọn các mục này rồi `solid trash done`')
        for s in reports:
            report.build_one(s, strict=False)
        report.build_index()
        return {'ok': True, 'message': 'Đã đóng việc.', 'trash_left': trash}
    return {'ok': False, 'message': 'Không tìm thấy việc nào đã giao biên bản này.'}


class Handler(BaseHTTPRequestHandler):
    server_version = 'solid-book'

    def reply(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        # Trang biên bản mở bằng file:// (origin null): cho đọc kết quả; request là text/plain nên không cần preflight.
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == '/api/health':
            return self.reply(200, {'ok': True})
        self.reply(404, {'ok': False, 'message': 'Chỉ có POST /api/accept.'})

    def do_POST(self):
        from lib import report
        if self.path != '/api/accept':
            return self.reply(404, {'ok': False, 'message': 'Chỉ có POST /api/accept.'})
        peers = peer_pids(self.client_address[1], self.server.server_address[1])
        if not peers or any(is_sandboxed(pid) for pid in peers):
            return self.reply(403, {'ok': False, 'message': 'Chỉ người dùng bấm được nút này; agent trong sandbox và trình duyệt của agent bị từ chối.'})
        try:
            data = json.loads(self.rfile.read(min(int(self.headers.get('Content-Length') or 0), 4096)))
            slug = data['slug']
        except (ValueError, KeyError, TypeError):
            return self.reply(422, {'ok': False, 'message': 'Cần {"slug"}.'})
        if not report.SLUG_RE.match(str(slug)):
            return self.reply(422, {'ok': False, 'message': 'Tên biên bản không hợp lệ.'})
        out = subprocess.run([sys.executable, '-X', 'utf8', __file__, 'accept', slug], cwd=ROOT, capture_output=True, text=True, encoding='utf-8', timeout=120)
        if out.returncode != 0:
            return self.reply(500, {'ok': False, 'message': (out.stderr or out.stdout).strip()[-400:]})
        result = json.loads(out.stdout.strip().splitlines()[-1])
        print(f'accept {slug}: {result["message"]}', flush=True)
        self.reply(200 if result['ok'] else 409, result)

    def log_message(self, *args):
        pass


if __name__ == '__main__':
    if sys.argv[1:2] == ['accept']:
        result = accept(sys.argv[2])
        print(json.dumps(result, ensure_ascii=False))
    else:
        from lib.report import BOOK_SERVER_PORT
        print(f'spec-book: nút "OK rồi" nghe ở http://127.0.0.1:{BOOK_SERVER_PORT}/api/accept', flush=True)
        ThreadingHTTPServer(('127.0.0.1', BOOK_SERVER_PORT), Handler).serve_forever()
