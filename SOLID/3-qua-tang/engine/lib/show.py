"""SOLID · show: CHO XEM SỚM — user phải được nhìn thứ đang làm trong lúc agent còn làm, không phải chờ tới lúc ship.

Vì sao có file này (2026-11-15, goal 0.19.2): user giao 10 việc lúc 19:40, việc đầu tiên chạy được lúc 22:30, và user chỉ được nhìn bản dùng thử lúc
15:06 hôm sau — sau khi phải hỏi "xong chưa nhỉ? … giờ vẫn chưa thấy gì". Triết lý "ship nhanh để user nghiệm thu" lúc đó chỉ là chữ trong AGENTS.md:
engine có chốt ép agent LÀM TIẾP tới khi ship (`stop.in_process`) và chốt ép ship phải ĐỦ (`ship.*`), không có chốt nào ép "user đã được nhìn".
Một luật không có máy gác thì agent quên là mất — nên luật này thành chốt:

  Đồng hồ đếm số phút LÀM VIỆC kể từ lần cuối user được nhìn (mốc: lúc nhận việc, lần `solid show` gần nhất, lần ship gần nhất và lúc quay lại làm
  sau khi user đã xem). Thời gian GOAL nằm ở BLOCKED (đang chờ user trả lời) không tính. Lời user nhắn giữa chừng KHÔNG phải mốc: họ nói thêm chứ
  chưa được nhìn gì. Quá `show.every_min` phút → hook từ chối sửa code sản phẩm và từ chối `git commit` (`pre.show_due`) cho tới khi agent
  `solid show "<một câu: user dùng thử được gì>" --media <ảnh / video có thật> [--req U…] [--dev-port N | --no-dev "vì sao"]`.

`solid show` không phải ship: không cần biên bản, không cần đo đủ, không cần xong hết. Nó chỉ cần THẬT: có ảnh / video là file tồn tại, và (project
có app chạy được, `show.need_dev`) có bản chạy thử đang mở ở một cổng thật sự đang nghe.
"""
import re
import socket
import time
from datetime import datetime

from . import pool

FMT = '%Y-%m-%d %H:%M %z'
COMMIT_RE = re.compile(r'(?:^|[\s;&|(])git\b[^|;&\n]*\scommit\b')


def _epoch(text):
    """'2026-11-14 19:40 +0700' → giây epoch (đúng múi giờ ghi trong chuỗi, không phụ thuộc múi giờ của máy đang chạy)."""
    return datetime.strptime(text, FMT).timestamp()


def settings():
    cfg = pool.config().get('show') or {}
    return {'enabled': bool(cfg.get('enabled', True)), 'every_min': int(cfg.get('every_min', 90)), 'need_dev': bool(cfg.get('need_dev', False))}


def anchor(goal):
    """Lần cuối user được nhìn: (giây epoch, 'vì sao là mốc'). Xem docstring đầu file để biết cái gì là mốc, cái gì không."""
    best = (_epoch(goal['created']), 'lúc nhận việc')
    prev = None
    for h in goal.get('history', []):
        st = h['status']
        if st == 'USER_REVIEWING':
            best = max(best, (_epoch(h['at']), 'lần ship gần nhất'))
        elif st == 'IN_PROCESS' and prev in ('USER_REVIEWING', 'QC_VALIDATION', 'COMPLETED'):
            best = max(best, (_epoch(h['at']), 'lúc quay lại làm sau khi user đã xem'))
        prev = st
    for s in goal.get('shows', []):
        best = max(best, (_epoch(s['at']), 'lần cho xem gần nhất'))
    return best


def blocked_seconds(goal, start, end):
    """Số giây GOAL nằm ở BLOCKED trong khoảng [start, end]: chờ user trả lời không phải là làm việc."""
    total, since = 0.0, None
    for h in goal.get('history', []):
        at = _epoch(h['at'])
        if h['status'] == 'BLOCKED':
            since = at
        elif since is not None:
            total += max(0.0, min(at, end) - max(since, start))
            since = None
    if since is not None:
        total += max(0.0, end - max(since, start))
    return total


def worked_min(goal, now=None):
    """(số phút làm việc kể từ lần cuối user được nhìn, 'mốc là gì', 'mốc lúc nào')."""
    now = time.time() if now is None else now
    at, why = anchor(goal)
    return max(0, int((now - at - blocked_seconds(goal, at, now)) // 60)), why, time.strftime('%Y-%m-%d %H:%M', time.localtime(at))


def stretches(goal, now=None):
    """Các quãng agent LÀM VIỆC mà user không được nhìn gì, tính bằng phút, theo thứ tự thời gian — số thật cho thẻ "flow đã làm gì" của biên bản.
    Một quãng bắt đầu lúc nhận việc / lúc quay lại làm sau khi user đã xem / ngay sau một lần cho xem, và kết thúc ở lần cho xem hoặc lần ship kế tiếp
    (quãng cuối còn mở thì tính tới `now`). Thời gian chờ user trả lời câu hỏi (BLOCKED) được trừ ra."""
    now = time.time() if now is None else now
    evs = [(_epoch(h['at']), 0, h['status']) for h in goal.get('history', [])] + [(_epoch(x['at']), 1, 'SHOW') for x in goal.get('shows', [])]
    out, start, working, prev = [], _epoch(goal['created']), True, None

    def close(end):
        out.append(max(0, int((end - start - blocked_seconds(goal, start, end)) // 60)))

    for at, _, st in sorted(evs):
        if st == 'SHOW':
            if working:
                close(at)
                start = at
        elif st in ('USER_REVIEWING', 'QC_VALIDATION', 'COMPLETED'):
            if working:
                close(at)
            working = False
        elif st == 'IN_PROCESS' and not working:
            start, working = at, True
        prev = st
    if working and goal.get('status') in ('IN_PROCESS', 'BLOCKED'):
        close(now)
    return out


def due(goal, now=None, every_min=None):
    """None = chưa tới hạn. Tới hạn: dict(minutes, why, since, every). Chỉ tính khi GOAL đang IN_PROCESS."""
    if not goal or goal.get('status') != 'IN_PROCESS':
        return None
    if every_min is None and not settings()['enabled']:  # project tắt chốt đồng hồ (`show.enabled: false`): lệnh `solid show` vẫn dùng được
        return None
    every = settings()['every_min'] if every_min is None else every_min
    minutes, why, since = worked_min(goal, now)
    return {'minutes': minutes, 'why': why, 'since': since, 'every': every} if minutes > every else None


def guards(tool, command):
    """Lệnh Bash có phải một lần `git commit` không (chốt cho-xem-sớm gác cả commit: sửa file bằng sed / python rồi commit cũng là làm việc)."""
    return tool == 'Bash' and bool(COMMIT_RE.search(command or ''))


def listening(port):
    try:
        with socket.create_connection(('127.0.0.1', int(port)), timeout=1.5):
            return True
    except (OSError, ValueError):
        return False


def human(minutes):
    h, m = divmod(int(minutes), 60)
    return f'{h} giờ {m:02d} phút' if h else f'{m} phút'


def line(goal, now=None):
    """Một dòng cho brief / lời nhắc mỗi lượt: agent thấy đồng hồ TRƯỚC khi bị chặn."""
    if not goal or goal.get('status') != 'IN_PROCESS':
        return ''
    if not settings()['enabled']:
        return ''
    every = settings()['every_min']
    minutes, why, since = worked_min(goal, now)
    n = len(goal.get('shows', []))
    left = every - minutes
    tail = f'còn {human(left)} nữa là hook chặn sửa code' if left >= 0 else f'QUÁ HẠN {human(-left)}: hook đang chặn sửa code và commit'
    return (f'Cho xem sớm: user được nhìn lần cuối {since} ({why}); đã làm {human(minutes)} từ đó, {tail}. Đã cho xem {n} lần. '
            f'Có thứ chạy được là `solid show "<user dùng thử được gì>" --media <ảnh> …` ngay, không chờ hạn.')


# ---------- tự kiểm: chốt này cũng phải có ca "phải chặn" và ca "phải cho qua" như mọi cổng ----------

def _goal(created, history=(), shows=(), status='IN_PROCESS'):
    return {'status': status, 'created': created, 'history': [{'at': a, 'status': s} for a, s in history], 'shows': [{'at': a} for a in shows]}


CASES = [
    # Ca thật của goal 0.19.2 (sổ của phiên 261114-11db05aa): nhận việc 19:40, commit đầu tiên 22:30, chưa cho xem lần nào.
    ('ca thật 0.19.2: 170 phút làm việc, chưa cho xem', _goal('2026-11-14 19:40 +0700', [('2026-11-14 19:40 +0700', 'IN_PROCESS')]), '2026-11-14 22:30 +0700', 'block'),
    ('ca thật 0.19.2: sáng hôm sau vẫn chưa cho xem', _goal('2026-11-14 19:40 +0700', [('2026-11-14 19:40 +0700', 'IN_PROCESS')]), '2026-11-15 09:44 +0700', 'block'),
    ('đã cho xem lúc 21:05 thì 22:30 còn trong hạn', _goal('2026-11-14 19:40 +0700', [('2026-11-14 19:40 +0700', 'IN_PROCESS')], ['2026-11-14 21:05 +0700']), '2026-11-14 22:30 +0700', 'allow'),
    ('cho xem một lần không đủ cho cả đêm', _goal('2026-11-14 19:40 +0700', [('2026-11-14 19:40 +0700', 'IN_PROCESS')], ['2026-11-14 21:05 +0700']), '2026-11-14 23:00 +0700', 'block'),
    ('đúng 90 phút: còn trong hạn', _goal('2026-11-14 19:40 +0700'), '2026-11-14 21:10 +0700', 'allow'),
    ('91 phút: quá hạn', _goal('2026-11-14 19:40 +0700'), '2026-11-14 21:11 +0700', 'block'),
    ('vừa ship xong, user góp ý, quay lại làm: đồng hồ tính lại từ đó',
     _goal('2026-11-14 19:40 +0700', [('2026-11-14 19:40 +0700', 'IN_PROCESS'), ('2026-11-15 15:58 +0700', 'USER_REVIEWING'), ('2026-11-15 16:03 +0700', 'IN_PROCESS')]),
     '2026-11-15 16:40 +0700', 'allow'),
    ('thời gian chờ user trả lời câu hỏi không tính là làm việc',
     _goal('2026-11-14 19:40 +0700', [('2026-11-14 19:40 +0700', 'IN_PROCESS'), ('2026-11-14 20:00 +0700', 'BLOCKED'), ('2026-11-15 08:00 +0700', 'IN_PROCESS')]),
     '2026-11-15 08:30 +0700', 'allow'),
    ('hỏi user rồi làm tiếp không xoá được nợ cho xem',
     _goal('2026-11-14 19:40 +0700', [('2026-11-14 19:40 +0700', 'IN_PROCESS'), ('2026-11-14 21:00 +0700', 'BLOCKED'), ('2026-11-14 21:05 +0700', 'IN_PROCESS')]),
     '2026-11-14 21:30 +0700', 'block'),
    ('đang chờ user nghiệm thu thì không có hạn', _goal('2026-11-14 19:40 +0700', [('2026-11-15 15:58 +0700', 'USER_REVIEWING')], status='USER_REVIEWING'), '2026-11-16 09:00 +0700', 'allow'),
]

COMMIT_CASES = [
    ('git -C /x/app-core commit -q -m "0.19.2: panels"', True),
    ('cd repo && git add -A && git commit -m x', True),
    ('git -C app-core log --oneline | grep commit', False),
    ('echo "nhớ commit sau"', False),
    ('git -C app-core status --short', False),
]


def selftest():
    errs = []
    real = _goal('2026-11-14 19:40 +0700', [('2026-11-14 19:40 +0700', 'IN_PROCESS'), ('2026-11-15 15:52 +0700', 'BLOCKED'), ('2026-11-15 15:54 +0700', 'IN_PROCESS'),
                                            ('2026-11-15 15:58 +0700', 'USER_REVIEWING')], status='USER_REVIEWING')
    if stretches(real) != [1216]:  # 20 giờ 18 phút trừ 2 phút chờ user trả lời: quãng user không được nhìn gì của goal 0.19.2
        errs.append(f'chốt cho-xem-sớm: quãng không được nhìn của ca thật 0.19.2 phải là [1216] phút, đang {stretches(real)}')
    shown = dict(real, shows=[{'at': '2026-11-14 21:00 +0700'}, {'at': '2026-11-14 22:20 +0700'}])
    if stretches(shown)[:2] != [80, 80]:
        errs.append(f'chốt cho-xem-sớm: hai lần cho xem phải cắt thành các quãng 80 phút, đang {stretches(shown)}')
    for name, goal, at, expect in CASES:
        got = 'block' if due(goal, _epoch(at), every_min=90) else 'allow'
        if got != expect:
            errs.append(f'chốt cho-xem-sớm: ca "{name}" phải {expect}, đang {got}')
    for command, expect in COMMIT_CASES:
        if guards('Bash', command) != expect:
            errs.append(f'chốt cho-xem-sớm: lệnh `{command}` {"phải" if expect else "không được"} tính là commit')
    return errs
