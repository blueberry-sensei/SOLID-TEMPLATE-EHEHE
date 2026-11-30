"""SOLID · hooks: nối engine vào vòng đời phiên của agent (Claude Code hook; agent khác gọi `solid brief`).

  SessionStart      tạo/nạp workbench mini; sau auto-compact thì ép nội dung workbench quay lại transcript
  UserPromptSubmit  chép nguyên văn lời người dùng + nhắc trạng thái GOAL
  PreToolUse        cổng sai lầm (gates) + "chưa dựng GOAL/recall thì chưa được sửa code sản phẩm" + "làm quá hạn mà user chưa được nhìn gì
                    thì chưa được sửa code / commit" (lib/show.py)
  Stop              giữ agent trong vòng lặp tới khi GOAL về đúng trạng thái được phép dừng

Hook lỗi thì KHÔNG được làm sập phiên: ghi lỗi vào workbench-pool/.index/hook-errors.log, in ra stderr, thoát mã 0.
"""
import json
import os
import re
import sys
import traceback
from pathlib import Path

from . import checks, effect, gates, pool, reread, show
from .pool import Session

EDIT_TOOLS = ('Write', 'Edit', 'MultiEdit', 'NotebookEdit')

LOOP = ('Vòng làm việc: (1) workbench: việc dở của phiên / CLI trước thì `solid session list` → `session resume <workbench>` → (2) `goal set` (lời user nguyên văn) + `recall` → '
        '(3) làm rõ + thảo luận với user (tối đa 3 câu, kèm đề xuất) → (4) tự code, tự review đủ 5 tiêu chí QC, gate máy, chạy thật E2E đúng vai, KHÔNG dùng sub-agent; '
        'có thứ chạy được là `solid show` cho user nhìn ngay → (5) biên bản theo template SOLID + `goal ship` → (6) user feedback (`goal feedback`, giao lại phải kèm bài học) '
        'hoặc ưng (`goal approve`), hoặc user bấm "OK rồi" trên biên bản → (7) QC 5 làn song song (convention · performance · security · compat · uiux), mỗi làn một sub-agent '
        'context sạch, chờ đủ rồi sửa MỘT thể → (8) `goal complete` + dọn rác.')

NEXT = {
    None: 'Chưa có GOAL. Việc phải sửa file / chạy app: làm rõ điều chưa rõ rồi `solid goal set`. Hỏi đáp thuần thì không cần.',
    'IN_PROCESS': 'Làm tới khi tự thấy tốt nhất rồi `solid goal ship`. Cần user quyết thì `solid goal block "lý do"`.',
    'USER_REVIEWING': 'Chờ user. Lời tiếp theo là feedback → `solid goal feedback "<nguyên văn>"`; là ưng ý → `solid goal approve`.',
    'QC_VALIDATION': 'Chạy QC mọi làn SONG SONG trong hộp kín, CHỜ ĐỦ kết quả rồi mới sửa một thể (`solid qc status`).',
    'BLOCKED': 'Đang chờ user gỡ chặn. Có câu trả lời thì `solid goal resume`.',
    'COMPLETED': 'GOAL đã xong. Việc mới → `solid goal set` mới.',
}


def cmd():
    return pool.CLI


def brief(sess, compact=False):
    cfg = pool.config()
    out = [f"=== SOLID · {cfg['project']} · workbench {sess.id} ==="]
    if compact:
        out.append('VỪA AUTO-COMPACT: phần dưới là workbench của chính phiên này — tin nó hơn trí nhớ.')
    out.append(LOOP)
    out.append(f'CLI: `{cmd()} <lệnh>` (viết tắt `solid` trong các dòng dưới; `--help` để xem đủ).')
    goal = sess.goal
    if not goal:
        out.append('GOAL: ' + NEXT[None])
    else:
        out.append(f"GOAL [{goal['status']}] {goal['title']}")
        # Mới nhất trước: workbench vượt ngân sách thì phần bị cắt là yêu cầu CŨ NHẤT, không phải điều user vừa chốt (2026-11-21: bản cũ in cũ → mới
        # rồi cắt đuôi, mất đúng câu "0.20.5 là version cuối").
        out.append('  Yêu cầu, MỚI NHẤT TRƯỚC (đủ nguyên văn: `solid reread`):')
        for u in reversed(goal.get('requests', [])):
            out.append(f"  {u['id']} (nguyên văn): {u['text'][:700]}")
        for c in goal.get('clarified', []):
            out.append(f'  đã làm rõ: {c[:300]}')
        for f in goal.get('feedback', [])[-3:]:
            out.append(f"  feedback {f['at']}: {f['text'][:400]}")
        if goal.get('ship'):
            out.append(f"  đã ship: biên bản `{goal['ship'].get('report')}` · {goal['ship'].get('at')}")
        out.append('  Bước kế: ' + NEXT[goal['status']])
        if show.line(goal):
            out.append('  ' + show.line(goal))
    trash = sess.open_trash()
    if trash:
        out.append('RÁC CHƯA DỌN (dọn xong thì `solid trash done <id>`): ' + '; '.join(f"#{t['id']} {t['what']}" for t in trash))
    log = sess.tail_log(6)
    if log:
        out.append('NHẬT KÝ GẦN NHẤT:\n' + '\n'.join(log))
    recall = sess.dir / 'recall.md'
    if recall.exists():
        out.append('KIẾN THỨC + SAI LẦM ĐÃ NẠP CHO GOAL NÀY:\n' + recall.read_text())
    elif goal:
        out.append('CHƯA RECALL: `solid recall "<mô tả việc>" "<tên module/triệu chứng>"` trước khi sửa code.')
    errs = pool.POOL / '.index' / 'hook-errors.log'
    if errs.exists() and errs.stat().st_size:
        out.append(f'CẢNH BÁO: hook của engine từng lỗi — xem {errs}')
    text = '\n'.join(out)
    budget = cfg['brief_budget']
    if len(text) > budget:
        text = text[:budget] + f'\n… (cắt cho vừa ngân sách; đọc đủ ở {sess.dir}/recall.md và log.md)'
    return text


def on_session_start(p):
    sid, source = p.get('session_id'), p.get('source', 'startup')
    sess = Session.find(sid)
    if not sess:
        # Phiên resume/compact mà chưa có workbench = phiên có từ trước khi gắn engine: không ép giữa chừng.
        sess = Session.find(sid, create=True, meta={'legacy': source in ('resume', 'compact'), 'source': source, 'cwd': p.get('cwd')})
    if source == 'compact' and sess.enforced:
        sess.event('compact')
        reread.arm(sess)  # mọi công cụ bị chặn tới khi `solid reread` in xong phần cuối (lib/reread.py)
    if not sess.enforced:
        print(f'SOLID: engine workflow mới đã gắn vào project, nhưng phiên này có từ trước nên không bị ràng buộc. Muốn dùng: `{cmd()} session adopt`.')
        return
    print(brief(sess, compact=(source == 'compact')))
    if reread.due(sess):
        print(f'BẮT BUỘC NGAY BÂY GIỜ: chạy `{cmd()} reread` (lặp tới phần cuối) để đọc lại đủ lời user nguyên văn, trạng thái phát hành từ git, nhật ký. '
              'Mọi công cụ khác bị chặn tới khi đọc xong. Bản tóm tắt compact KHÔNG phải nguồn sự thật cho thứ máy kiểm được.')


def refresh_docs():
    """Trang liệt kê chốt + quyển sổ phải khớp thực tế ở mọi lượt (user: "tránh sau này sửa ở ngoài mà tài liệu không được update").
    Lỗi dựng tài liệu không được cản việc chính của hook: ghi vào sổ lỗi hook rồi đi tiếp."""
    try:
        from . import report
        report.refresh()
    except Exception:
        pool.append(pool.POOL / '.index' / 'hook-errors.log', f'[{pool.now()}] refresh_docs\n{traceback.format_exc()}\n')


def on_prompt(p):
    refresh_docs()
    sess = Session.find(p.get('session_id'))
    if not sess or not sess.enforced:
        return
    prompt = p.get('prompt') or ''
    pool.append(sess.dir / 'prompts.jsonl', json.dumps({'at': pool.now(), 'prompt': prompt[:20000]}, ensure_ascii=False) + '\n')
    goal = sess.goal
    status = goal['status'] if goal else None
    head = f"SOLID [{status or 'chưa có GOAL'}]" + (f" {goal['title']}" if goal else '')
    print(f'{head} — {NEXT[status]}' + (f'\n{show.line(goal)}' if show.line(goal) else ''))


DENIED = []


def deny(reason):
    DENIED.append(reason)
    print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'deny', 'permissionDecisionReason': reason}}, ensure_ascii=False))


def product_path(path):
    """Đường dẫn có nằm trong code sản phẩm (config.product_paths) không."""
    if not path:
        return False
    full = Path(path) if os.path.isabs(path) else pool.ROOT / path
    try:
        rel = full.resolve().relative_to(pool.ROOT)
    except ValueError:
        return False
    rel = rel.as_posix()
    return any(rel.startswith(pp.rstrip('/') + '/') or rel == pp.rstrip('/') for pp in pool.config()['product_paths'])


REREAD_RE = re.compile(r'^\s*(cd\s+\S+\s*(&&|;)\s*)?(py(\.exe)?\s+-3|python3?(\.exe)?)(\s+-X\s+utf8)?\s+\S*solid\.py\s+(--session\s+\S+\s+)?reread\s*$')


def on_pre_tool(p):
    sess = Session.find(p.get('session_id'))
    if not sess or not sess.enforced:
        return
    tool, tin = p.get('tool_name', ''), p.get('tool_input') or {}
    # Sau auto-compact: chưa đọc lại đủ sự thật của phiên thì không được làm gì khác (lib/reread.py).
    if reread.due(sess) and not (tool == 'Bash' and REREAD_RE.match(tin.get('command') or '')):
        deny(checks.say('pre.reread', f'Vừa auto-compact: chưa đọc lại sự thật của phiên. Chạy `{cmd()} reread` (một lệnh riêng, lặp tới phần cuối) TRƯỚC mọi việc khác — '
             'lời user nguyên văn mới nhất trước, trạng thái phát hành từ git, nhật ký. Bản tóm tắt compact không phải nguồn sự thật.'))
        sess.event('guard_block', why='reread', tool=tool, what=effect.excerpt(tool, tin))
        return
    goal = sess.goal
    status = goal['status'] if goal else None
    blocked = gates.evaluate(tool, tin, {'status': status, 'root': str(pool.ROOT)})
    if blocked:
        why = ' | '.join(f'{gid}: {msg}' for gid, msg in blocked)
        deny(checks.say('pre.gate', f'CỔNG SAI LẦM chặn lệnh này — {why}. Đọc workbench-pool/mistakes/{blocked[0][0]}.md rồi làm cách đúng; cổng chặn oan thì '
             f'sửa cổng + ca thử rồi `solid gate oan {blocked[0][0]} --doing "…" --happened "…" --result "…"`, không lách.'))
        sess.event('gate_block', gates=[gid for gid, _ in blocked], tool=tool, what=effect.excerpt(tool, tin), why=blocked[0][1][:300])
        return
    editing = tool in EDIT_TOOLS and product_path(gates.field_value(tool, tin, 'path'))
    # Cho xem sớm (lib/show.py): làm quá hạn mà user chưa được nhìn gì thì chưa được sửa code sản phẩm, cũng chưa được commit.
    owed = show.due(goal) if editing or show.guards(tool, tin.get('command', '')) else None
    if owed:
        deny(checks.say('pre.show_due', f"Chưa được {'sửa code sản phẩm' if editing else 'commit'}: đã làm {show.human(owed['minutes'])} kể từ {owed['why']} ({owed['since']}) "
             f"mà user chưa được nhìn gì (hạn {owed['every']} phút). Cho user xem thứ đang có NGAY: chụp ảnh / quay bản đang chạy, mở bản chạy thử, rồi "
             '`solid show "<một câu: user dùng thử được gì>" --media <đường dẫn tuyệt đối> [--req U…] [--dev-port <cổng> | --no-dev "vì sao"]` và nói câu đó với user '
             'trong lượt này. Đây không phải ship: không cần xong hết, không cần biên bản.'))
        sess.event('guard_block', why='show', path=gates.field_value(tool, tin, 'path') if editing else effect.excerpt(tool, tin), minutes=owed['minutes'])
        return
    if editing:
        if status != 'IN_PROCESS':
            deny(checks.say('pre.goal', f'Chưa được sửa code sản phẩm: GOAL đang {status or "chưa có"}. ' + NEXT[status]))
            sess.event('guard_block', why='goal', path=gates.field_value(tool, tin, 'path'))
        elif goal.get('needs_recall', True):
            deny(checks.say('pre.recall', 'Chưa được sửa code sản phẩm: chưa nạp kiến thức + sai lầm cho GOAL này. Chạy `solid recall "<mô tả việc>" "<module/triệu chứng>"` trước.'))
            sess.event('guard_block', why='recall', path=gates.field_value(tool, tin, 'path'))


def on_stop(p):
    refresh_docs()
    sess = Session.find(p.get('session_id'))
    if not sess or not sess.enforced:
        return
    if reread.due(sess):  # vừa compact mà chưa đọc lại: không được dừng (không nhả sau 2 lần như các chốt dừng khác)
        print(json.dumps({'decision': 'block', 'reason': 'SOLID · ' + checks.say('stop.reread', f'Vừa auto-compact: chạy `{cmd()} reread` tới phần cuối trước khi làm hay trả lời gì.')}, ensure_ascii=False))
        sess.event('stop_block', status='reread')
        return
    goal = sess.goal
    if not goal:
        return
    state = pool.read_json(sess.dir / 'stop.json', {}) or {}
    wait = sess.dir / 'wait.flag'
    if wait.exists():  # agent đã nói rõ đang chờ việc nền / chờ user trả lời câu hỏi: cho dừng đúng một lần
        wait.unlink()
        return
    status = goal['status']
    why = None
    if status == 'IN_PROCESS':
        why = checks.say('stop.in_process', 'GOAL còn IN_PROCESS: chưa được dừng. Làm tiếp tới khi tự thấy tốt nhất rồi `solid goal ship …`; cần user quyết thì '
                         '`solid goal block "lý do"`; chỉ chờ việc nền / hỏi làm rõ thì `solid wait "lý do"` (một lần).')
    elif status == 'USER_REVIEWING':
        trash = sess.open_trash('review')
        if trash:
            why = checks.say('stop.trash_after_ship', 'Đã ship nhưng còn rác test chưa dọn: ' + '; '.join(f"#{t['id']} {t['what']}" for t in trash) + '. Dọn rồi `solid trash done <id>`.')
    elif status == 'QC_VALIDATION':
        lanes, qc = pool.config()['qc_lanes'], sess.qc.get('lanes', {})
        missing = [ln for ln in lanes if ln not in qc]
        fails = [ln for ln in lanes if qc.get(ln, {}).get('verdict') == 'FAIL']
        if missing:
            why = checks.say('stop.qc_missing', f"QC chưa đủ kết quả ({', '.join(missing)}). Chờ việc nền thì `solid wait \"QC đang chạy\"`; đừng sửa lẻ từng làn.")
        elif fails:
            why = checks.say('stop.qc_fail', f"QC FAIL ở {', '.join(fails)}: gom mọi issue, `solid goal qc-fail \"…\"`, sửa một thể rồi tự kiểm lại trước khi QC lại.")
        else:
            why = checks.say('stop.qc_pass', 'Mọi làn QC đã PASS: `solid goal complete` rồi gửi user biên bản nghiệm thu bản cuối.')
    elif status == 'COMPLETED':
        trash = sess.open_trash()
        if trash:
            why = checks.say('stop.trash_done', 'GOAL xong nhưng còn rác: ' + '; '.join(f"#{t['id']} {t['what']}" for t in trash) + '. Dọn rồi `solid trash done <id>`.')
    if not why:
        pool.write_json(sess.dir / 'stop.json', {'count': 0})
        return
    count = state.get('count', 0) + 1 if p.get('stop_hook_active') else 1
    if count > 2:  # không giam agent vô hạn: nhả sau 2 lần chặn liên tiếp, ghi lại để phiên sau thấy
        pool.write_json(sess.dir / 'stop.json', {'count': 0})
        sess.log(f'Hook Stop đã nhả sau 2 lần chặn ({status}): {why[:160]}')
        print(f'SOLID: nhả sau 2 lần chặn — {why}', file=sys.stderr)
        return
    pool.write_json(sess.dir / 'stop.json', {'count': count})
    print(json.dumps({'decision': 'block', 'reason': f'SOLID · {why}'}, ensure_ascii=False))
    sess.event('stop_block', status=status)


HANDLERS = {'session-start': on_session_start, 'prompt': on_prompt, 'pre-tool': on_pre_tool, 'stop': on_stop}


PATCH_FILE_RE = re.compile(r'^\*\*\* (?:Add|Update|Delete) File: (.+)$|^\*\*\* Move to: (.+)$', re.M)


def tool_calls(p):
    """Codex sends file edits as one `apply_patch` (tool_input.command = patch text): check each file it touches like a Claude `Write`,
    so gates and the GOAL/recall rules see one path at a time. Other payloads pass through unchanged."""
    if p.get('tool_name') in ('PowerShell', 'shell', 'shell_command'):  # Claude Code trên Windows / tên shell khác của Codex: chốt như Bash
        return [{**p, 'tool_name': 'Bash'}]
    if p.get('tool_name') != 'apply_patch':
        return [p]
    patch = (p.get('tool_input') or {}).get('command') or ''
    added = '\n'.join(line[1:] for line in patch.splitlines() if line.startswith('+'))
    cwd = Path(p.get('cwd') or os.getcwd())
    paths = [a or b for a, b in PATCH_FILE_RE.findall(patch)]
    return [{**p, 'tool_name': 'Write', 'tool_input': {'file_path': str(cwd / path.strip()), 'content': added}} for path in paths]


def run(event):
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        # Codex hooks may be machine-wide (managed requirements.toml): outside this project they do nothing.
        where = Path(payload.get('cwd') or os.getcwd()).resolve()
        if where != pool.ROOT and pool.ROOT not in where.parents:
            sys.exit(0)
        for call in tool_calls(payload) if event == 'pre-tool' else [payload]:
            HANDLERS[event](call)
            if DENIED:
                break
    except Exception:
        log = pool.POOL / '.index' / 'hook-errors.log'
        try:
            pool.append(log, f'[{pool.now()}] hook {event}\n{traceback.format_exc()}\n')
        except Exception:
            pass
        print(f'SOLID: hook {event} lỗi (đã ghi {log}); không chặn phiên.', file=sys.stderr)
    sys.exit(0)
