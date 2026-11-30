"""SOLID · gates: dạng thứ hai của một sai lầm — bài test gắn thẳng vào hook, agent quên luật vẫn bị chặn.

Một cổng là file `workbench-pool/mistakes/gates/<M-xxxx>.json`:
  {
    "id": "M-0006", "title": "…",
    "rules": [ {"tool": "Bash", "field": "command", "pattern": "regex", "unless": "regex", "message": "chặn vì…"} ],
    "tests": [ {"tool": "Bash", "input": {"command": "…"}, "expect": "block"}, {…, "expect": "allow"} ]
  }
field: command (Bash) · path (Read/Write/Edit…) · text (nội dung ghi) · any (toàn bộ tool_input dạng JSON).
Cổng phải tự chứng minh: có ít nhất một ca `block` và một ca `allow`, và `solid gate test` phải xanh.
Cổng phải có `"plain"`: một câu lời thường cho user (cổng này giữ họ khỏi chuyện gì) — hiện trên trang liệt kê chốt.
Cần logic phức tạp hơn regex thì thêm "py": "<file>.py" có hàm check(tool, tool_input, ctx) -> chuỗi lý do | None.

`{CMD}` trong pattern / unless = "tới đây là chỗ một lệnh được GỌI" (đầu dòng, sau ; & | ( then do else, sau `bash -c '`, kèm các tiền tố
VAR=… env sudo exec nohup setsid timeout N). Cổng chặn một công cụ thì viết `{CMD}tên-công-cụ…` chứ không `\\btên-công-cụ\\b`: lệnh chỉ
NHẮC tên công cụ trong chú thích, heredoc, chuỗi của sed / grep không phải là lệnh gọi nó (đã chặn oan 3 lần ngày 2026-11-14).
Dấu tách lệnh nằm trong chuỗi có nháy hoặc sau `\\` không tính là chỗ tách lệnh (`calls_view`), trừ chuỗi của `bash -c` / `eval` và `$( … )`.
"""
import importlib.util
import json
import re

from . import pool


CMD = r"""(?:^|[;&|(]|\b(?:then|do|else)\b|\b(?:bash|sh)\s+-l?c\s+["'])\s*(?:(?:[A-Za-z_]\w*=\S*|env(?:\s+-[A-Za-z]+(?:\s+[A-Za-z_]\w*)?)*|sudo|exec|nohup|setsid|timeout\s+\S+)\s+)*"""


def expand(pattern):
    return pattern.replace('{CMD}', CMD)


SEP = ';&|(\n'
RUNS_STRING = re.compile(r"""(?:\b(?:bash|sh)\s+-l?c|\beval)\s+$""")


def calls_view(cmd):
    """Bản của lệnh chỉ còn những chỗ shell THẬT SỰ tách lệnh. Dấu ; & | ( và xuống dòng nằm trong chuỗi có nháy, hoặc đứng sau `\\`,
    là dữ liệu (mẫu tìm của grep, script của sed) → đổi thành khoảng trắng. Giữ nguyên: chuỗi giao cho `bash -c` / `sh -c` / `eval`
    và phần trong `$( … )` của chuỗi nháy kép — hai chỗ đó shell có chạy."""
    out, i, n, quote, runs, depth = [], 0, len(cmd), None, False, 0
    while i < n:
        c = cmd[i]
        if c == '\\' and quote != "'" and i + 1 < n:
            out.append('  ' if cmd[i + 1] in SEP and not runs and not depth else cmd[i:i + 2])
            i += 2
            continue
        if quote is None:
            if c in '"\'':
                quote, runs = c, bool(RUNS_STRING.search(''.join(out)))
        elif c == quote and not depth:
            quote = None
        elif quote == '"' and c == '(' and cmd[i - 1] == '$':
            depth += 1
        elif depth and c == ')':
            depth -= 1
        elif c in SEP and not runs and not depth:
            c = ' '
        out.append(c)
        i += 1
    return ''.join(out)


HEREDOC = re.compile(r"""<<(-?)\s*(['"]?)([A-Za-z_]\w*)\2""")
SHELLS = {'bash', 'sh', 'zsh', 'dash', 'ksh', 'source', '.'}


def strip_heredocs(cmd):
    """Thân heredoc giao cho chương trình KHÔNG phải shell (python3, node, cat > file, tee…) là dữ liệu shell này không chạy → thay bằng dòng
    trống (giữ số dòng). Heredoc giao cho bash / sh / zsh… vẫn giữ: shell đó chạy từng dòng. Chặn oan 2026-11-22: heredoc python3 sửa file test có
    chuỗi `sh -c '…; xdotool …'` (lệnh chạy trong máy ảo qua SSH) bị M-0025 coi là gọi xdotool trên máy này."""
    lines = cmd.split('\n')
    out, i = [], 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1
        m = HEREDOC.search(line)
        if not m:
            continue
        seg = re.split(r'[;&|(]', line[:m.start()])[-1].strip().split()
        words = [w for w in seg if not re.match(r'^[A-Za-z_]\w*=', w) and w not in ('sudo', 'env', 'exec', 'nohup', 'setsid', 'timeout', 'command')]
        prog = words[0].rsplit('/', 1)[-1] if words else ''
        tag, dash = m.group(3), m.group(1) == '-'
        keep = prog in SHELLS
        while i < len(lines):
            body = lines[i]
            i += 1
            if (body.lstrip('\t') if dash else body) == tag:
                out.append(body)
                break
            out.append(body if keep else '')
    return '\n'.join(out)


def found(pattern, val):
    return re.search(expand(pattern), calls_view(strip_heredocs(val)) if '{CMD}' in pattern else val, re.S | re.M)


def gates_dir():
    return pool.POOL / 'mistakes' / 'gates'


def load():
    d = gates_dir()
    out = []
    if not d.exists():
        return out
    for p in sorted(d.glob('*.json')):
        g = json.loads(p.read_text())
        g['_path'] = p
        out.append(g)
    return out


def field_value(tool, tin, field):
    if field == 'command':
        return tin.get('command') if tool == 'Bash' else None
    if field == 'path':
        return tin.get('file_path') or tin.get('notebook_path') or tin.get('path')
    if field == 'text':
        parts = [tin.get(k) for k in ('content', 'new_string', 'new_source') if tin.get(k)]
        parts += [e.get('new_string', '') for e in tin.get('edits', []) if isinstance(e, dict)]
        return '\n'.join(parts) if parts else None
    if field == 'any':
        return json.dumps(tin, ensure_ascii=False)
    raise ValueError(f'field lạ: {field}')


def _py_check(gate, tool, tin, ctx):
    path = gate['_path'].parent / gate['py']
    spec = importlib.util.spec_from_file_location(f"gate_{gate['id'].replace('-', '_')}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.check(tool, tin, ctx)


def evaluate(tool, tin, ctx=None, only=None):
    """Trả list (id cổng, lý do chặn) cho một lần gọi tool."""
    ctx = ctx or {}
    blocked = []
    for g in (only if only is not None else load()):
        if g.get('disabled'):
            continue
        for r in g.get('rules', []):
            if not re.fullmatch(r.get('tool', '.*'), tool):
                continue
            if r.get('when_status') and ctx.get('status') not in r['when_status']:
                continue
            val = field_value(tool, tin, r.get('field', 'any'))
            if val is None:
                continue
            if found(r['pattern'], val) and not (r.get('unless') and found(r['unless'], val)):
                blocked.append((g['id'], r.get('message') or g.get('title', '')))
                break
        else:
            if g.get('py'):
                why = _py_check(g, tool, tin, ctx)
                if why:
                    blocked.append((g['id'], why))
    return blocked


def selftest(only_id=None):
    """Chạy ca thử của từng cổng. Trả (số cổng, list lỗi). Cổng chưa từng chặn được gì thì chưa chứng minh được gì."""
    errors, n = [], 0
    for g in load():
        if only_id and g['id'] != only_id:
            continue
        n += 1
        tests = g.get('tests', [])
        if not (g.get('plain') or '').strip():  # trang liệt kê chốt (lib/report.py build_gates) viết cho user: mỗi cổng một câu lời thường
            errors.append(f"{g['id']}: thiếu `plain` — một câu lời thường nói cổng này giữ cho user khỏi chuyện gì")
        if not any(t['expect'] == 'block' for t in tests) or not any(t['expect'] == 'allow' for t in tests):
            errors.append(f"{g['id']}: thiếu ca thử — cần ít nhất một ca block và một ca allow")
            continue
        for i, t in enumerate(tests):
            try:
                got = 'block' if evaluate(t['tool'], t['input'], t.get('ctx'), only=[g]) else 'allow'
            except Exception as e:
                errors.append(f"{g['id']} ca {i + 1}: cổng lỗi khi chạy: {e}")
                continue
            if got != t['expect']:
                errors.append(f"{g['id']} ca {i + 1}: mong {t['expect']} nhưng ra {got} — {json.dumps(t['input'], ensure_ascii=False)[:160]}")
    return n, errors
