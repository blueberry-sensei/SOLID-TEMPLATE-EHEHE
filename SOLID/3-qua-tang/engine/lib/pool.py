"""SOLID · pool: đường dẫn, cấu hình, khoá file, workbench mini theo phiên.

Engine nằm ở <root>/.solid (bê nguyên sang project khác được); dữ liệu của project nằm ở <root>/workbench-pool.
Chỉ dùng thư viện chuẩn của Python.
"""
import json
import os
import re
import time
from contextlib import contextmanager
from pathlib import Path

try:  # Linux / macOS
    import fcntl
except ImportError:  # Windows: khoá bằng msvcrt trên byte đầu của file .lock
    fcntl = None
    import msvcrt

ENGINE = Path(__file__).resolve().parent.parent
ROOT = Path(os.environ.get('SOLID_ROOT') or ENGINE.parent).resolve()
POOL = ROOT / 'workbench-pool'
PYTHON = os.environ.get('SOLID_PYTHON') or ('py -3 -X utf8' if os.name == 'nt' else 'python3')
CLI = f'{PYTHON} .solid/solid.py'
VERSION = (ENGINE / 'VERSION').read_text().strip() if (ENGINE / 'VERSION').exists() else '0'

STATUSES = ('IN_PROCESS', 'USER_REVIEWING', 'QC_VALIDATION', 'BLOCKED', 'COMPLETED')
# Chuyển trạng thái hợp lệ của GOAL (sơ đồ workflow): khoá = trạng thái hiện tại.
TRANSITIONS = {
    None: ('IN_PROCESS',),
    'IN_PROCESS': ('USER_REVIEWING', 'BLOCKED'),
    'USER_REVIEWING': ('IN_PROCESS', 'QC_VALIDATION', 'COMPLETED', 'BLOCKED'),
    'QC_VALIDATION': ('IN_PROCESS', 'COMPLETED', 'BLOCKED'),
    'BLOCKED': ('IN_PROCESS',),
    'COMPLETED': ('IN_PROCESS',),
}

DEFAULT_CONFIG = {
    'project': ROOT.name,
    'embedding': {'url': 'http://127.0.0.1:2019/v1/embeddings', 'model': 'bge-m3', 'timeout': 30, 'batch': 16},
    # Ngưỡng cosine: >= fuse → coi là CÙNG một tri thức/sai lầm (phải gộp hoặc nói rõ vì sao khác); >= related → báo liên quan.
    'similarity': {'fuse': 0.70, 'related': 0.60},
    # Thư mục code sản phẩm: sửa file trong đây phải có GOAL đang IN_PROCESS và đã recall.
    'product_paths': [],
    'qc_lanes': ['code', 'e2e'],
    'brief_budget': 9000,
    # Cho xem sớm (lib/show.py): làm quá every_min phút mà user chưa được nhìn gì thì hook chặn sửa code sản phẩm + commit.
    # need_dev: project có app chạy được → mỗi lần cho xem phải kèm bản chạy thử đang mở thật (cổng đang nghe), hoặc lý do chưa có.
    'show': {'enabled': True, 'every_min': 90, 'need_dev': False},
    # Bản đã phát hành của sản phẩm = phiên bản ghi trong `file` tại `ref` của `repo` (đường dẫn tính từ thư mục gốc). Biên bản loại release có
    # version <= phiên bản đó thì trạng thái trên sổ là ĐÃ PHÁT HÀNH, bất kể ai quên cập nhật (lib/report.py reality). None = không dò.
    'release': None,
}


def now():
    return time.strftime('%Y-%m-%d %H:%M %z')


def today():
    return time.strftime('%Y-%m-%d')


def config():
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    p = POOL / 'config.json'
    if p.exists():
        user = json.loads(p.read_text(encoding='utf-8'))
        for k, v in user.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    return cfg


@contextmanager
def locked(path):
    """Khoá độc quyền theo file .lock cạnh `path` — nhiều phiên cùng ghi một pool."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(str(path) + '.lock', 'w') as fh:
        if fcntl:
            fcntl.flock(fh, fcntl.LOCK_EX)
        else:
            for _ in range(600):  # msvcrt.LK_LOCK tự thử 10 lần/giây trong 1 giây; lặp tới ~60 giây
                try:
                    msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError:
                    continue
        try:
            yield
        finally:
            if fcntl:
                fcntl.flock(fh, fcntl.LOCK_UN)
            else:
                fh.seek(0)
                try:
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:  # lần khoá trên đã hết lượt chờ: không có gì để mở
                    pass


def read_json(path, default=None):
    path = Path(path)
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding='utf-8'))


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
    os.replace(tmp, path)


def append(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with locked(path):
        with open(path, 'a') as fh:
            fh.write(text)


# ---------- workbench mini theo phiên ----------

def current_session_id(explicit=None):
    # Codex puts its thread id in every shell it runs (CODEX_SESSION_ID) and sends the same id to hooks: CLI and hooks share one workbench.
    return explicit or os.environ.get('CODEX_SESSION_ID') or os.environ.get('SOLID_SESSION') or os.environ.get('CLAUDE_CODE_SESSION_ID') or None


def session_dir(session_id, create=False):
    """Thư mục workbench mini của phiên: sessions/<ngày>-<8 ký tự đầu của session id>."""
    if not session_id:
        return None
    short = re.sub(r'[^A-Za-z0-9]', '', session_id)[:8]
    base = POOL / 'sessions'
    # Phiên CLI khác (Claude → Codex → AGY) nối tiếp workbench cũ: `solid session resume <workbench>` ghi alias id phiên mới → thư mục cũ.
    linked = (read_json(base / 'aliases.json', {}) or {}).get(session_id)
    if linked and (base / linked).is_dir():
        return base / linked
    if base.exists():
        for d in sorted(base.iterdir()):
            if d.is_dir() and d.name.endswith('-' + short):
                return d
    if not create:
        return None
    d = base / f"{time.strftime('%y%m%d')}-{short}"
    d.mkdir(parents=True, exist_ok=True)
    return d


class Session:
    """Workbench mini: goal.json, recall.md, log.md, prompts.jsonl, trash.json, qc.json, events.jsonl."""

    def __init__(self, sdir):
        self.dir = Path(sdir)
        self.id = self.dir.name

    @classmethod
    def find(cls, session_id=None, create=False, meta=None):
        sid = current_session_id(session_id)
        d = session_dir(sid, create=create)
        if not d:
            return None
        s = cls(d)
        if create and not (d / 'session.json').exists():
            write_json(d / 'session.json', {'session_id': sid, 'workbench_id': d.name, 'created': now(), 'engine': VERSION, **(meta or {})})
        return s

    @property
    def meta(self):
        return read_json(self.dir / 'session.json', {}) or {}

    def set_meta(self, **kw):
        m = self.meta
        m.update(kw)
        write_json(self.dir / 'session.json', m)

    @property
    def enforced(self):
        """Phiên có trước khi engine được gắn (legacy) thì hook chỉ đứng nhìn, không chặn."""
        m = self.meta
        return bool(m) and not m.get('legacy')

    # --- goal ---
    @property
    def goal(self):
        return read_json(self.dir / 'goal.json')

    def save_goal(self, goal):
        write_json(self.dir / 'goal.json', goal)

    def move(self, status, note=''):
        goal = self.goal
        cur = goal['status'] if goal else None
        if status not in TRANSITIONS.get(cur, ()):
            raise SystemExit(f"GOAL đang {cur}: không chuyển thẳng sang {status} được (cho phép: {', '.join(TRANSITIONS.get(cur, ())) or 'không có'}).")
        goal['status'] = status
        goal.setdefault('history', []).append({'at': now(), 'status': status, 'note': note})
        self.save_goal(goal)
        self.log(f"GOAL → {status}" + (f": {note}" if note else ''))
        return goal

    # --- nhật ký sống sót qua auto-compact ---
    def log(self, text, files=None, nxt=None):
        line = f"- [{now()}] {text}"
        if files:
            line += f"\n  - file: {', '.join(files)}"
        if nxt:
            line += f"\n  - tiếp: {nxt}"
        append(self.dir / 'log.md', line + '\n')

    def tail_log(self, n=8):
        p = self.dir / 'log.md'
        if not p.exists():
            return []
        blocks = re.split(r'\n(?=- \[)', p.read_text().strip())
        return blocks[-n:]

    # --- sổ rác: mọi thứ tạo ra để test phải được dọn ---
    @property
    def trash(self):
        return read_json(self.dir / 'trash.json', []) or []

    def save_trash(self, items):
        write_json(self.dir / 'trash.json', items)

    def open_trash(self, phase=None):
        """Rác chưa dọn. phase='review' bỏ qua thứ được giữ tới khi GOAL xong (bản dev cho user dùng thử…)."""
        out = []
        for it in self.trash:
            if it.get('done'):
                continue
            if phase == 'review' and it.get('keep') == 'complete':
                continue
            out.append(it)
        return out

    # --- QC ---
    @property
    def qc(self):
        return read_json(self.dir / 'qc.json', {}) or {}

    def save_qc(self, data):
        write_json(self.dir / 'qc.json', data)

    # --- sổ sự kiện: để thấy flow đã làm gì trong phiên (lib/effect.py) ---
    def event(self, kind, **data):
        append(self.dir / 'events.jsonl', json.dumps({'at': now(), 'kind': kind, **data}, ensure_ascii=False) + '\n')

    def events(self):
        p = self.dir / 'events.jsonl'
        if not p.exists():
            return []
        out = []
        for line in p.read_text().splitlines():
            if not line.strip():
                continue
            try:
                out.append(json.loads(line))
            except ValueError:  # dòng cuối ghi dở khi phiên bị giết giữa chừng: bỏ đúng dòng đó, không bỏ cả sổ
                continue
        return out
