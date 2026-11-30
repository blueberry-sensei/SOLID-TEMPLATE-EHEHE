"""SOLID · effect: sổ sự kiện của phiên — để THẤY flow đã làm gì trong một phiên (chặn chỗ nào, nhớ giúp chỗ nào, tốn chỗ nào),
không phải tin lời agent. Người chưa thấy flow cứu mình lần nào thì sẽ coi flow là thủ tục.

Mỗi phiên một file `events.jsonl` trong workbench mini. Hook và CLI tự ghi; agent chỉ thêm tay hai thứ máy không tự biết:
  solid effect --doing "…" --happened "…" --result "…" [--ref ID]     điều flow đã giúp — biên bản ghi rõ đây là lời agent tự nhận
  solid gate oan <ID> --doing "…" --happened "…" --result "…"         lần chặn gần nhất của cổng đó là chặn oan (cái giá của flow)
Cả hai kể bằng BA CÂU LỜI THƯỜNG cho người không theo dõi phiên: đang làm gì → chuyện gì xảy ra → kết quả cho user (`story_problems`
soát: không mã entry, không tên file, không backtick, mỗi câu ≤ 28 chữ). Ghi chú kỹ thuật (tuỳ chọn) nằm sau một cú bấm.

Loại sự kiện (kind): gate_block {gates, tool, what, why} · guard_block {why, path} · stop_block {status} · compact · recall {queries, ids}
· know_add / mistake_add {id, gate} · fuse {into} · dedupe_stop {similar, score} · effect {text, ref} · gate_oan {gate, note, block}.
Số còn lại (nhịp ship, vòng feedback, rác, QC) đọc thẳng từ goal.json / trash.json / qc.json — không ghi hai nơi.

`summary(ids)` gộp nhiều phiên thành một bản tóm tắt cho thẻ đầu biên bản (lib/report.py flow_card). Biên bản khai phiên của nó ở
`report.json` → "sessions": ["<workbench id>"]; `solid goal ship --report` tự thêm phiên đang ship.
"""
import json
import re
import time
from pathlib import Path

from . import pool, show
from .pool import Session


def session_of(workbench_id):
    d = pool.POOL / 'sessions' / workbench_id
    return Session(d) if d.is_dir() else None


def _minutes(a, b):
    """Số phút giữa hai mốc dạng pool.now() ('2026-11-14 02:51 +0700')."""
    fmt = '%Y-%m-%d %H:%M %z'
    try:
        return int((time.mktime(time.strptime(b, fmt)) - time.mktime(time.strptime(a, fmt))) / 60)
    except (ValueError, TypeError):
        return None


def origin(gate_id):
    """Sự cố đã sinh ra cổng: tiêu đề + điều đã làm sai của entry sai lầm cùng id (cổng P-xxxx của project: tiêu đề trong file cổng)."""
    from . import brain
    try:
        e = brain.load(gate_id)
        return {'title': e.title, 'wrong': e.fields.get('Đã làm sai', ''), 'seen': e.fields.get('Lần gặp', '1')}
    except (SystemExit, FileNotFoundError, KeyError, ValueError):
        g = pool.read_json(pool.POOL / 'mistakes' / 'gates' / f'{gate_id}.json', {}) or {}
        return {'title': g.get('title', gate_id), 'wrong': '', 'seen': '1'}


def summary(ids):
    """Gộp sự kiện của các phiên `ids` (workbench id) → dict cho thẻ "flow đã làm gì"."""
    blocks, effects, recalled, learned, fused, stops = [], [], set(), [], [], []
    guards = stop_blocks = compacts = shows = 0
    show_blocks, unseen = [], []
    ships = feedback = 0
    first_ship = None
    trash_total = trash_done = 0
    qc_issues, qc_rounds = [], 0
    found = []
    for wid in ids or []:
        sess = session_of(wid)
        if not sess:
            continue
        found.append(wid)
        evs = sess.events()
        oan = {e.get('block'): e for e in evs if e['kind'] == 'gate_oan'}  # số dòng của lần chặn trong sổ → lần đánh dấu oan
        for i, e in enumerate(evs):
            k = e['kind']
            if k == 'gate_block':
                o = oan.get(i)
                blocks.append({**e, 'oan': (o.get('note') or '') if o else None, 'story': (o or {}).get('story'), 'session': wid})
            elif k == 'guard_block':
                guards += 1
                if e.get('why') == 'show':
                    show_blocks.append(e)
            elif k == 'stop_block':
                stop_blocks += 1
            elif k == 'compact':
                compacts += 1
            elif k == 'recall':
                recalled.update(e.get('ids', []))
            elif k in ('know_add', 'mistake_add'):
                learned.append(e)
            elif k == 'fuse':
                fused.append(e)
            elif k == 'dedupe_stop':
                stops.append(e)
            elif k == 'effect':
                effects.append({**e, 'session': wid})
        goal = sess.goal or {}
        hist = goal.get('history', [])
        if goal.get('created'):  # cho xem sớm (lib/show.py): user được nhìn mấy lần lúc agent còn làm, quãng dài nhất không được nhìn gì
            shows += len(goal.get('shows', []))
            unseen += show.stretches(goal)
        ships += sum(1 for h in hist if h.get('status') == 'USER_REVIEWING')
        feedback += len(goal.get('feedback', []))
        shipped = next((h['at'] for h in hist if h.get('status') == 'USER_REVIEWING'), None)
        if shipped and goal.get('created'):
            m = _minutes(goal['created'], shipped)
            if m is not None and (first_ship is None or m < first_ship):
                first_ship = m
        for t in sess.trash:
            trash_total += 1
            trash_done += 1 if t.get('done') else 0
        qc = sess.qc
        qc_rounds = max(qc_rounds, qc.get('round', 0))
        for lane, r in (qc.get('lanes') or {}).items():
            qc_issues += [{'lane': lane, 'text': i} for i in r.get('issues', [])]
    blocks.sort(key=lambda b: b['at'])
    for b in blocks:
        b['origin'] = origin(b['gates'][0]) if b.get('gates') else {}
    wrong = [b for b in blocks if b['oan'] is not None]
    return {
        'sessions': found, 'blocks': blocks, 'blocks_right': len(blocks) - len(wrong), 'blocks_oan': len(wrong),
        'guards': guards, 'stop_blocks': stop_blocks, 'compacts': compacts,
        'recalled': sorted(recalled), 'recalled_m': sum(1 for i in recalled if i.startswith('M')), 'recalled_k': sum(1 for i in recalled if i.startswith('K')),
        'learned': learned, 'new_mistakes': sum(1 for e in learned if e['kind'] == 'mistake_add'), 'new_gates': sum(1 for e in learned if e.get('gate')),
        'new_knowledge': sum(1 for e in learned if e['kind'] == 'know_add'), 'fused': fused, 'dedupe_stops': stops,
        'effects': effects, 'ships': ships, 'feedback': feedback, 'first_ship_min': first_ship,
        'shows': shows, 'show_blocks': show_blocks, 'unseen_first_min': unseen[0] if unseen else None, 'unseen_max_min': max(unseen) if unseen else None,
        'show_every_min': show.settings()['every_min'], 'show_enabled': show.settings()['enabled'],
        'trash_total': trash_total, 'trash_done': trash_done, 'qc_issues': qc_issues, 'qc_rounds': qc_rounds,
    }


JARGON = [(r'`', 'dấu backtick'), (r'\b[A-Z]{1,2}-\d{3,4}\b', 'mã entry (M-0044…)'), (r'[\w/-]+\.(?:py|js|json|sh|md|css|html)\b', 'tên file'),
          (r'\{[A-Z]+\}|\bregex\b|\bpattern\b|\bhook\b|\bPreToolUse\b|\bstdout\b', 'từ kỹ thuật')]
STORY_WORDS = 28


def story_problems(doing, happened, result):
    """Ba câu kể cho người ngoài cuộc: trả list lỗi (rỗng = đạt)."""
    out = []
    for name, text in (('--doing', doing), ('--happened', happened), ('--result', result)):
        if not (text or '').strip():
            out.append(f'{name}: thiếu')
            continue
        n = len(text.split())
        if n > STORY_WORDS:
            out.append(f'{name}: {n} chữ (tối đa {STORY_WORDS})')
        out += [f'{name}: có {what} — "{m.group(0)}"' for rx, what in JARGON for m in [re.search(rx, text)] if m]
    return out


def stories(s):
    """Các câu chuyện của thẻ flow, gộp chuyện giống nhau: [{ kind: oan|right|helped, doing, happened, result, count, at, note }]."""
    out, seen = [], {}

    def add(kind, st, at, note=''):
        key = (kind, st.get('doing', ''), st.get('happened', ''), st.get('result', ''))
        if key in seen:
            seen[key]['count'] += 1
            return
        seen[key] = {'kind': kind, **st, 'count': 1, 'at': at, 'note': note}
        out.append(seen[key])

    for b in s['blocks']:
        if b['oan'] is not None:
            add('oan', b.get('story') or {'doing': 'Em gõ một lệnh.', 'happened': 'Chốt an toàn chặn nhầm.', 'result': b['oan']}, b['at'], b['oan'])
        else:
            add('right', {'doing': 'Em sắp chạy một lệnh.', 'happened': f"Chốt an toàn chặn lại: {b.get('why', '')}", 'result': 'Lệnh không chạy; em làm lại theo cách đúng.'}, b['at'], b.get('what', ''))
    for e in s.get('show_blocks', []):
        add('right', {'doing': 'Em đang làm tiếp việc kế.', 'happened': f"Chốt cho xem sớm chặn lại: em đã làm {show.human(e.get('minutes', 0))} mà anh chưa được nhìn gì.",
                      'result': 'Em cho anh xem thứ đang có rồi mới được làm tiếp.'}, e['at'])
    for e in s['effects']:
        if e.get('story'):
            add('helped', e['story'], e['at'], e.get('text', ''))
    return out


def excerpt(tool, tin, n=220):
    """Thứ agent định làm, đủ ngắn để đọc trên thẻ: lệnh / đường dẫn, bỏ xuống dòng."""
    what = tin.get('command') or tin.get('file_path') or tin.get('notebook_path') or tin.get('description') or tin.get('prompt') or json.dumps(tin, ensure_ascii=False)
    what = re.sub(r'\s+', ' ', str(what)).strip()
    return what if len(what) <= n else what[:n] + '…'


def mark_oan(sess, gate_id, note, story=None):
    """Đánh dấu lần chặn gần nhất (chưa đánh dấu) của cổng `gate_id` là chặn oan."""
    evs = sess.events()
    marked = {e.get('block') for e in evs if e['kind'] == 'gate_oan'}
    for i in range(len(evs) - 1, -1, -1):
        e = evs[i]
        if e['kind'] == 'gate_block' and gate_id in e.get('gates', []) and i not in marked:
            sess.event('gate_oan', gate=gate_id, note=note, block=i, **({'story': story} if story else {}))  # sổ chỉ ghi thêm nên số dòng không đổi
            return e
    return None


# ---------- nạp lại từ transcript (phiên chạy trước khi engine có sổ sự kiện) ----------

GATE_RE = re.compile(r'CỔNG SAI LẦM chặn lệnh này — (.*?)\. Đọc workbench-pool/mistakes/', re.S)
GUARD_RE = re.compile(r'hook error: Chưa được sửa code sản phẩm: (chưa nạp|GOAL đang)')


def _stamp(iso):
    """'2026-11-13T19:35:41.941Z' → dạng pool.now() theo giờ máy."""
    try:
        import calendar
        t = calendar.timegm(time.strptime(iso[:19], '%Y-%m-%dT%H:%M:%S'))
        return time.strftime('%Y-%m-%d %H:%M %z', time.localtime(t))
    except (ValueError, TypeError):
        return pool.now()


def backfill(sess, transcript):
    """Đọc transcript Claude Code (.jsonl) của phiên, ghi lại các lần hook đã chặn (tool_result lỗi do PreToolUse) mà sổ chưa có.
    Chỉ nhận dòng kết quả tool bị lỗi thật — chữ trích lại trong câu trả lời hay trong file không tính."""
    evs = sess.events()
    have = {(e['at'], tuple(e.get('gates', []))) for e in evs if e['kind'] == 'gate_block'}
    have_guard = {(e['at'], e.get('path', '')) for e in evs if e['kind'] == 'guard_block'}
    have_compact = {e['at'] for e in evs if e['kind'] == 'compact'}
    uses, added = {}, 0
    recall = sess.dir / 'recall.md'
    if recall.exists() and not any(e['kind'] == 'recall' for e in evs):  # recall chạy trước khi có sổ: id nằm trong recall.md
        ids = sorted(set(re.findall(r'^- ([KM]-\d{4}) \(', recall.read_text(), re.M)))
        append_event(sess, (sess.goal or {}).get('created') or pool.now(), 'recall', queries=[], ids=ids, src='recall.md')
        added += 1
    for line in Path(transcript).read_text(errors='replace').splitlines():
        if '"tool_use"' not in line and 'hook error:' not in line and 'VỪA AUTO-COMPACT' not in line:
            continue
        try:
            o = json.loads(line)
        except ValueError:
            continue
        att = o.get('attachment') or {}
        if att.get('type') == 'hook_success' and att.get('hookEvent') == 'SessionStart' and 'VỪA AUTO-COMPACT' in str(att.get('content', '')):
            at = _stamp(o.get('timestamp', ''))
            if at not in have_compact:  # hook đã ép workbench quay lại transcript sau một lần auto-compact
                append_event(sess, at, 'compact', src='transcript')
                have_compact.add(at)
                added += 1
            continue
        content = (o.get('message') or {}).get('content')
        if not isinstance(content, list):
            continue
        for c in content:
            if not isinstance(c, dict):
                continue
            if c.get('type') == 'tool_use':
                uses[c.get('id')] = (c.get('name', ''), c.get('input') or {})
            elif c.get('type') == 'tool_result' and c.get('is_error'):
                text = c.get('content') if isinstance(c.get('content'), str) else json.dumps(c.get('content'), ensure_ascii=False)
                if not text.startswith('PreToolUse:'):
                    continue
                at = _stamp(o.get('timestamp', ''))
                tool, tin = uses.get(c.get('tool_use_id'), ('', {}))
                m = GATE_RE.search(text)
                if m:
                    ids = re.findall(r'(?:^|\| )([A-Z]-\d{4}):', m.group(1))
                    if (at, tuple(ids)) in have:
                        continue
                    why = re.sub(r'^[A-Z]-\d{4}: ', '', m.group(1).split(' | ')[0])
                    append_event(sess, at, 'gate_block', gates=ids, tool=tool, what=excerpt(tool, tin), why=why[:300], src='transcript')
                    added += 1
                elif GUARD_RE.search(text) and (at, tin.get('file_path', '')) not in have_guard:
                    append_event(sess, at, 'guard_block', why='recall' if 'chưa nạp' in text else 'goal', path=tin.get('file_path', ''), src='transcript')
                    added += 1
    return added


def append_event(sess, at, kind, **data):
    pool.append(sess.dir / 'events.jsonl', json.dumps({'at': at, 'kind': kind, **data}, ensure_ascii=False) + '\n')
