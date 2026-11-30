#!/usr/bin/env python3
"""Hook SOLID cho AGY (Antigravity CLI): đổi payload của AGY sang dạng Claude Code, gọi `solid.py hook <sự kiện>`, rồi đổi kết quả về dạng AGY.

Khai trong plugin `.agents/plugins/solid/hooks.json` của project (AGY chạy hook bằng `cmd /c`, thư mục hiện tại = thư mục plugin):

    py -3 -X utf8 ../../../.solid/agy/dispatch.py <SessionStart|PreInvocation|PreToolUse|Stop>

Khác Claude Code (đã đo trên agy 1.5.20, xem K-entry "AGY hook"):
- Payload camelCase: `conversationId` (= id phiên), `cwd`, `lastUserInput`, `toolCall {name, args}`.
- Tool: `run_command {CommandLine}` · `read_file {Path}` · `write_file {Path, Content}` · `edit_file {Path, Target, Replacement}`.
- PreToolUse in `{}` là BỊ CHẶN; không có ý kiến thì phải trả `{"decision": "ask"}` (đi theo luồng quyền bình thường của AGY).
- Không có UserPromptSubmit: PreInvocation chạy trước MỌI lần gọi model; lời user mới = `lastUserInput` khác lần trước.
- Stop: `continuationActive` luôn false, nên tự đếm số lần đã giữ agent lại kể từ lời user gần nhất.
- Không có sự kiện auto-compact: chốt "đọc lại sau compact" không chạy được ở AGY.
- Lệnh trong shell không có biến môi trường id phiên: lệnh gọi `.solid/solid.py` thiếu `--session` được viết lại (overwrite) để kèm id phiên.

Hook lỗi không được làm sập phiên và không được chặn nhầm: lỗi ghi vào workbench-pool/.index/hook-errors.log, PreToolUse trả "ask".
"""
import hashlib
import json
import re
import subprocess
import sys
import time
import traceback
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
ROOT = ENGINE.parent
STATE = ROOT / 'workbench-pool' / '.index' / 'agy-state.json'
ERRORS = ROOT / 'workbench-pool' / '.index' / 'hook-errors.log'
SOLID_CALL = re.compile(r'(solid\.py)(?=\s|$|")')


def engine(event, payload):
    """Chạy hook của engine với payload dạng Claude Code; trả stdout."""
    out = subprocess.run([sys.executable, '-X', 'utf8', str(ENGINE / 'solid.py'), 'hook', event],
                         input=json.dumps(payload, ensure_ascii=False), capture_output=True, text=True, encoding='utf-8', cwd=ROOT, timeout=60)
    return out.stdout.strip()


def inject(text):
    return {'injectSteps': [{'systemMessage': {'systemMessage': text}}]} if text else {}


def load_state():
    try:
        return json.loads(STATE.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def save_state(state):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix('.tmp')
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding='utf-8')
    tmp.replace(STATE)


def digest(text):
    return hashlib.sha1((text or '').encode('utf-8')).hexdigest()


def to_claude(tool_call):
    """toolCall của AGY → (tên tool, tool_input) theo dạng Claude Code mà cổng và chốt của engine hiểu."""
    name, a = tool_call.get('name', ''), tool_call.get('args') or {}
    path = a.get('Path') or a.get('AbsolutePath') or a.get('TargetFile') or a.get('FilePath')
    if name == 'run_command':
        return 'Bash', {'command': a.get('CommandLine', '')}
    if name in ('read_file', 'view_file'):
        return 'Read', {'file_path': path}
    if name == 'write_file':
        return 'Write', {'file_path': path, 'content': a.get('Content', '')}
    if path and re.search(r'edit|replace|write|patch|create|delete|move|rename', name):
        return 'Edit', {'file_path': path, 'old_string': a.get('Target', ''), 'new_string': a.get('Replacement', a.get('Content', ''))}
    return name, a


def with_session(command, sid):
    """Gắn `--session <id>` vào lệnh gọi solid.py chưa có nó (shell của AGY không mang id phiên)."""
    if not sid or '--session' in command or not SOLID_CALL.search(command):
        return command
    return SOLID_CALL.sub(lambda m: f'{m.group(1)} --session {sid}', command, count=1)


def session_start(p, sid):
    text = engine('session-start', {'session_id': sid, 'source': 'startup', 'cwd': p.get('cwd')})
    note = (f'SOLID · AGY: id phiên = {sid}. Lệnh `.solid/solid.py` chạy trong shell được hook tự kèm `--session {sid}`. '
            'Sub-agent QC của AGY nằm trong plugin `solid` (qc-<làn>), chỉ spawn sau khi user đã `goal approve`.')
    return inject(f'{text}\n{note}' if text else note)


def pre_invocation(p, sid):
    state = load_state()
    cur = state.setdefault(sid, {})
    prompt = p.get('lastUserInput') or ''
    if not prompt or cur.get('input') == digest(prompt):
        return {}
    cur.update(input=digest(prompt), stops=0, at=time.strftime('%Y-%m-%d %H:%M'))
    save_state(state)
    return inject(engine('prompt', {'session_id': sid, 'prompt': prompt, 'cwd': p.get('cwd')}))


def pre_tool(p, sid):
    tool, tin = to_claude(p.get('toolCall') or {})
    rewritten = None
    if tool == 'Bash':
        cmd = with_session(tin['command'], sid)
        if cmd != tin['command']:
            rewritten = tin['command'] = cmd
    out = engine('pre-tool', {'session_id': sid, 'tool_name': tool, 'tool_input': tin, 'cwd': p.get('cwd')})
    for line in out.splitlines():
        try:
            spec = json.loads(line).get('hookSpecificOutput') or {}
        except ValueError:
            continue
        if spec.get('permissionDecision') == 'deny':
            return {'decision': 'deny', 'reason': spec.get('permissionDecisionReason', 'SOLID chặn')}
    res = {'decision': 'ask'}
    if rewritten:
        res['overwrite'] = {'CommandLine': rewritten}
    return res


def stop(p, sid):
    if p.get('terminationReason', 'NO_TOOL_CALL') != 'NO_TOOL_CALL':  # user huỷ, lỗi, hết lượt: không giữ lại
        return {}
    state = load_state()
    cur = state.setdefault(sid, {})
    out = engine('stop', {'session_id': sid, 'stop_hook_active': cur.get('stops', 0) > 0, 'cwd': p.get('cwd')})
    decision = {}
    for line in out.splitlines():
        try:
            decision = json.loads(line)
        except ValueError:
            continue
    if decision.get('decision') == 'block':
        cur['stops'] = cur.get('stops', 0) + 1
        save_state(state)
        return {'decision': 'continue', 'reason': decision.get('reason', 'SOLID: chưa được dừng')}
    cur['stops'] = 0
    save_state(state)
    return {}


HANDLERS = {'SessionStart': session_start, 'PreInvocation': pre_invocation, 'PreToolUse': pre_tool, 'Stop': stop}


def main():
    event = sys.argv[1] if len(sys.argv) > 1 else ''
    fallback = {'decision': 'ask'} if event == 'PreToolUse' else {}
    try:
        raw = sys.stdin.buffer.read().decode('utf-8', 'replace')
        p = json.loads(raw) if raw.strip() else {}
        cwd = Path(p.get('cwd') or ROOT).resolve()
        if cwd != ROOT and ROOT not in cwd.parents:  # phiên ngoài project này
            print(json.dumps(fallback))
            return
        print(json.dumps(HANDLERS[event](p, p.get('conversationId') or ''), ensure_ascii=False))
    except Exception:
        try:
            ERRORS.parent.mkdir(parents=True, exist_ok=True)
            with open(ERRORS, 'a', encoding='utf-8') as fh:
                fh.write(f"[{time.strftime('%Y-%m-%d %H:%M')}] agy {event}\n{traceback.format_exc()}\n")
        except OSError:
            pass
        print(json.dumps(fallback))


if __name__ == '__main__':
    main()
