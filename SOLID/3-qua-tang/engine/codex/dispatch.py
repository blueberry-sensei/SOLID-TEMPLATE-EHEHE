#!/usr/bin/env python3
"""Hook SOLID cho mọi phiên Codex trên máy: `/etc/codex/requirements.toml` (managed) gọi file này, file này tìm `.solid/solid.py` của dự án
chứa thư mục phiên (đi ngược từ `cwd` của payload lên gốc) rồi chuyển nguyên payload cho nó. Dự án không có SOLID: không làm gì.

    python3 /usr/local/lib/solid/dispatch.py <session-start|prompt|pre-tool|stop>
"""
import json
import os
import subprocess
import sys
from pathlib import Path

raw = sys.stdin.read()
try:
    cwd = Path((json.loads(raw) if raw.strip() else {}).get('cwd') or os.getcwd()).resolve()
except ValueError:
    cwd = Path(os.getcwd()).resolve()
engine = next((d / '.solid' / 'solid.py' for d in (cwd, *cwd.parents) if (d / '.solid' / 'solid.py').is_file()), None)
if engine is None:
    sys.exit(0)
out = subprocess.run([sys.executable, '-X', 'utf8', str(engine), 'hook', sys.argv[1]], input=raw, capture_output=True, text=True, encoding='utf-8', cwd=cwd)
sys.stdout.write(out.stdout)
sys.stderr.write(out.stderr)
sys.exit(out.returncode)
