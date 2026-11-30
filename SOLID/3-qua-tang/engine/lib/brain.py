"""SOLID · brain: kho tri thức theo định dạng sổ tay (entry + sự kiện) (entry + sự kiện do agent tự bóc), nhúng bằng model embedding
cục bộ, xếp hạng lại (re-ranking), chống trùng (fusion) và truy xuất.

File markdown là chân lý; index sqlite là thứ dẫn xuất, xoá đi dựng lại được (`solid reindex --rebuild`).
Không có LLM nào trong đường ghi/đọc: brain chỉ chia sự kiện và gọi model embedding.
"""
import hashlib
import json
import math
import re
import sqlite3
import urllib.request
from array import array
from pathlib import Path

from . import pool

KINDS = {'K': 'knowledge', 'M': 'mistakes'}
HEAD_RE = re.compile(r'^## ([KM]-\d{4}) · \[(\d{4}-\d\d-\d\d)\] (.+?)\s*$')
FIELD_RE = re.compile(r'^- \*\*(.+?):\*\*\s*(.*)$')
TAG_RE = re.compile(r'(?<!\S)#[\w\-]+', re.U)
WORD_RE = re.compile(r'[\w\-./]{2,}', re.U)


class BrainOffline(Exception):
    pass


# ---------- entry ----------

class Entry:
    def __init__(self, id, date, title, tags, fields, events, path=None):
        self.id, self.date, self.title, self.tags = id, date, title, tags
        self.fields, self.events, self.path = fields, events, path

    @property
    def kind(self):
        return self.id[0]

    @property
    def status(self):
        return (self.fields.get('Trạng thái') or 'ACTIVE').split()[0]

    @property
    def active(self):
        return self.status == 'ACTIVE'

    def head_text(self):
        """Câu đại diện của entry: tiêu đề + luật (sai lầm) — dùng để so trùng."""
        rule = self.fields.get('Luật') or ''
        return f"{self.title}. {rule}".strip()

    def event_texts(self):
        """Sự kiện để nhúng: tiêu đề + các dòng `Sự kiện`; entry không có khối đó thì mỗi field là một sự kiện."""
        out = [f"{self.id} ({self.status}) {self.head_text()}"]
        if self.events:
            out += self.events
        else:
            out += [f"{k}: {v}" for k, v in self.fields.items() if k not in ('Trạng thái', 'Cổng', 'Nguồn') and v]
        return out

    def render(self):
        tags = (' · ' + ' '.join(self.tags)) if self.tags else ''
        lines = [f"## {self.id} · [{self.date}] {self.title}{tags}", '']
        for k, v in self.fields.items():
            lines.append(f"- **{k}:** {v}")
        if self.events:
            lines.append('- **Sự kiện:**')
            lines += [f"  - {e}" for e in self.events]
        return '\n'.join(lines) + '\n'

    def sha(self):
        return hashlib.sha256(self.render().encode()).hexdigest()


def parse_entry(text, path=None):
    lines = text.splitlines()
    m = None
    for i, ln in enumerate(lines):
        m = HEAD_RE.match(ln)
        if m:
            lines = lines[i + 1:]
            break
    if not m:
        raise ValueError(f"{path}: thiếu dòng tiêu đề `## K-0001 · [YYYY-MM-DD] Tiêu đề · #tag`")
    id, date, rest = m.groups()
    tags = TAG_RE.findall(rest)
    title = TAG_RE.sub('', rest).rstrip(' ·').strip()
    fields, events, cur, in_events = {}, [], None, False
    for ln in lines:
        fm = FIELD_RE.match(ln)
        if fm:
            in_events = fm.group(1) == 'Sự kiện'
            cur = None if in_events else fm.group(1)
            if cur:
                fields[cur] = fm.group(2).strip()
            continue
        if in_events and ln.strip().startswith('- '):
            events.append(ln.strip()[2:].strip())
        elif in_events and ln.startswith('    ') and events:
            events[-1] += ' ' + ln.strip()
        elif cur and ln.strip():
            fields[cur] = (fields[cur] + ' ' + ln.strip()).strip()
    return Entry(id, date, title, tags, fields, events, path)


def kind_dir(kind):
    return pool.POOL / KINDS[kind]


def load_all(kind=None):
    out = []
    for k in ([kind] if kind else KINDS):
        d = kind_dir(k)
        if not d.exists():
            continue
        for p in sorted(d.glob(f'{k}-*.md')):
            out.append(parse_entry(p.read_text(), p))
    return out


def load(id):
    p = kind_dir(id[0]) / f'{id}.md'
    if not p.exists():
        raise SystemExit(f'Không có entry {id} ({p}).')
    return parse_entry(p.read_text(), p)


def next_id(kind):
    d = kind_dir(kind)
    nums = [int(p.stem.split('-')[1]) for p in d.glob(f'{kind}-*.md')] if d.exists() else []
    return f"{kind}-{(max(nums) + 1 if nums else 1):04d}"


def save(entry):
    d = kind_dir(entry.kind)
    d.mkdir(parents=True, exist_ok=True)
    entry.path = d / f'{entry.id}.md'
    entry.path.write_text(entry.render())
    return entry.path


# ---------- embedding ----------

def embed(texts):
    """Gọi model embedding cục bộ (API kiểu OpenAI /v1/embeddings). Trả list vector đã chuẩn hoá."""
    cfg = pool.config()['embedding']
    out = []
    for i in range(0, len(texts), cfg['batch']):
        chunk = [t[:4000] for t in texts[i:i + cfg['batch']]]
        req = urllib.request.Request(cfg['url'], data=json.dumps({'input': chunk, 'model': cfg['model']}).encode(),
                                     headers={'content-type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=cfg['timeout']) as r:
                data = json.loads(r.read())
        except Exception as e:  # mất model embedding: tầng trên chuyển sang chế độ từ khoá và NÓI RÕ
            raise BrainOffline(f"model embedding không trả lời ({cfg['url']}): {e}")
        for row in sorted(data['data'], key=lambda r: r['index']):
            v = row['embedding']
            n = math.sqrt(math.sumprod(v, v)) or 1.0
            out.append([x / n for x in v])
    return out


def _blob(vec):
    return array('f', vec).tobytes()


def _vec(blob):
    a = array('f')
    a.frombytes(blob)
    return a


# ---------- index ----------

def db():
    p = pool.POOL / '.index' / 'brain.sqlite'
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(p, timeout=30)
    con.executescript('''
      create table if not exists entries(id text primary key, kind text, status text, date text, title text, tags text, path text, sha text, embedded int);
      create table if not exists events(entry_id text, n int, text text, vec blob);
      create index if not exists ev_entry on events(entry_id);
    ''')
    return con


def reindex(rebuild=False, quiet=False):
    """Đồng bộ file → index: chỉ nhúng lại entry đổi nội dung. Trả (thêm/đổi, xoá, offline?)."""
    con = db()
    if rebuild:
        con.executescript('delete from entries; delete from events;')
    known = {r[0]: (r[1], r[2]) for r in con.execute('select id, sha, embedded from entries')}
    entries = load_all()
    changed = [e for e in entries if known.get(e.id, (None, 0))[0] != e.sha() or not known[e.id][1]]
    gone = set(known) - {e.id for e in entries}
    offline = None
    for i in range(0, len(changed), 24):
        part = changed[i:i + 24]
        texts = [t for e in part for t in e.event_texts()]
        vecs = None
        if not offline:
            try:
                vecs = embed(texts)
            except BrainOffline as ex:
                offline = str(ex)
        k = 0
        for e in part:
            con.execute('delete from events where entry_id=?', (e.id,))
            for n, t in enumerate(e.event_texts()):
                con.execute('insert into events values(?,?,?,?)', (e.id, n, t, _blob(vecs[k]) if vecs else None))
                k += 1
            con.execute('insert or replace into entries values(?,?,?,?,?,?,?,?,?)',
                        (e.id, e.kind, e.status, e.date, e.title, ' '.join(e.tags), str(e.path), e.sha(), 1 if vecs else 0))
        con.commit()
        if not quiet:
            print(f'  nhúng {min(i + 24, len(changed))}/{len(changed)} entry…', flush=True)
    for id in gone:
        con.execute('delete from entries where id=?', (id,))
        con.execute('delete from events where entry_id=?', (id,))
    con.commit()
    con.close()
    return len(changed), len(gone), offline


def tokens(text):
    return {w.lower().strip('.,:;') for w in WORD_RE.findall(text)}


def _lex(qtok, text):
    if not qtok:
        return 0.0
    return len(qtok & tokens(text)) / len(qtok)


def search(query, kind=None, k=8, include_inactive=False, qvec=None):
    """Truy xuất: nhúng câu hỏi → cosine với từng sự kiện + điểm từ khoá → xếp hạng lại theo entry.

    Trả (kết quả, offline). Mỗi kết quả: dict(id, score, cos, title, status, hit, path).
    """
    reindex(quiet=True)
    con = db()
    offline = None
    if qvec is None:
        try:
            qvec = embed([query])[0]
        except BrainOffline as ex:
            offline = str(ex)
    qtok = tokens(query)
    best = {}
    sql = 'select e.entry_id, e.n, e.text, e.vec, t.status, t.title, t.path, t.kind from events e join entries t on t.id = e.entry_id'
    for entry_id, n, text, blob, status, title, path, ekind in con.execute(sql):
        if kind and ekind != kind:
            continue
        if not include_inactive and status != 'ACTIVE':
            continue
        cos = math.sumprod(qvec, _vec(blob)) if (qvec is not None and blob) else 0.0
        lex = _lex(qtok, text)
        score = (0.8 * cos + 0.2 * lex) if (qvec is not None and blob) else lex
        cur = best.setdefault(entry_id, {'id': entry_id, 'score': -1.0, 'cos': 0.0, 'title': title, 'status': status, 'hit': text, 'path': path, 'hits': 0, 'top': []})
        if n:  # sự kiện 0 là tiêu đề: không lặp lại trong phần trích
            cur['top'].append((score, text))
        if score > cur['score']:
            cur.update(score=score, cos=cos, hit=text)
        if score >= 0.5:
            cur['hits'] += 1
    con.close()
    out = list(best.values())
    for r in out:  # entry có nhiều sự kiện cùng khớp được cộng nhẹ
        r['score'] += 0.02 * min(3, max(0, r['hits'] - 1))
        r['top'] = [t for _, t in sorted(r['top'], reverse=True)[:4]]
    out.sort(key=lambda r: -r['score'])
    return out[:k], offline


def similar(entry, k=3):
    """So trùng trước khi ghi: entry mới giống entry CÙNG LOẠI nào nhất (cosine giữa câu đại diện + độ phủ sự kiện)."""
    reindex(quiet=True)
    try:
        vecs = embed([entry.head_text()] + entry.event_texts()[1:])
    except BrainOffline as ex:
        return [], str(ex)
    head, evs = vecs[0], vecs[1:] or [vecs[0]]
    con = db()
    rows = {}
    for entry_id, n, blob in con.execute('select e.entry_id, e.n, e.vec from events e join entries t on t.id=e.entry_id where t.kind=? and t.status=? and t.id!=?',
                                         (entry.kind, 'ACTIVE', entry.id)):
        if blob:
            rows.setdefault(entry_id, []).append((n, _vec(blob)))
    con.close()
    scored = []
    for entry_id, vs in rows.items():
        head_cos = max(math.sumprod(head, v) for n, v in vs if n == 0) if any(n == 0 for n, _ in vs) else 0.0
        cover = sum(max(math.sumprod(e, v) for _, v in vs) for e in evs) / len(evs)
        scored.append((0.6 * head_cos + 0.4 * cover, entry_id))
    scored.sort(reverse=True)
    return scored[:k], None
