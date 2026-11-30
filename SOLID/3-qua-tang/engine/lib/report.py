"""SOLID · report: biên bản nghiệm thu (HTML tĩnh, design system Neo-Brutalism) + sổ index ở thư mục gốc project.

Nguồn của một biên bản là workbench-pool/reports/<slug>/report.json (agent sửa file này trong suốt vòng đời goal), ảnh / video để ở
<slug>/media/. `solid report build <slug>` sinh <slug>/index.html và dựng lại <root>/index.html (quyển sổ: mọi biên bản, đánh số theo version).

report.json:
  { "title", "tagline", "product", "version", "prev" (bản so sánh), "kind": "release" | "workflow", "date", "status",
    "sessions": [ "<workbench id>" ] (phiên đã làm ra bản này — `goal ship` tự thêm; có thì đầu biên bản có thẻ "flow đã làm gì"),
    "stats": [ { "value", "unit", "label", "tone" } ],
    "sections": [ { "type", "id", "title", "lead", … } ] }
Loại section: asks · metrics · flow · states · arch · steps · cards · list · gallery · html (xem từng hàm render_*).
Chữ trong JSON là chữ thường; **đậm** và `code` được đổi sang HTML, mọi thứ khác được escape.
"""
import html
import json
import re
import shutil
import subprocess
from pathlib import Path

from . import pool

TONES = ('sun', 'sky', 'green', 'pink', 'lilac', 'ink', 'paper', 'red')
# Nút "OK rồi" trên biên bản gọi `.solid/book-server.py` ở cổng này (chạy nền, vd systemd user; xem .solid/README.md).
BOOK_SERVER_PORT = 2027
ACCEPTABLE = ('USER_REVIEWING', 'QC_VALIDATION')
SLUG_RE = re.compile(r'^[a-z0-9][a-z0-9.\-]*$')

STATUS = {'IN_PROCESS': ('ĐANG LÀM', ''), 'USER_REVIEWING': ('CHỜ ANH NGHIỆM THU', ''), 'QC_VALIDATION': ('ĐANG QC', ''),
          'BLOCKED': ('ĐANG CHỜ ANH QUYẾT', ''), 'COMPLETED': ('ĐÃ NGHIỆM THU', 'ok'),
          'REWORK': ('ĐANG SỬA THEO GÓP Ý', ''), 'RELEASED': ('ĐÃ PHÁT HÀNH', 'ok')}


# ---------- trạng thái THẬT của một biên bản ----------
# User 2026-11-15: "0.19.1 vẫn ghi chờ anh chốt, mà 0.19.2 cũng thế… nếu commit đã release thì sổ phải đưa về chốt và release rồi". Trường `status`
# trong report.json do agent ghi tay một lần lúc tạo và không ai sửa lại → sổ nói dối. Từ đây trạng thái hiển thị do MÁY suy ra (reality), trường
# ghi tay chỉ còn là bản chép; bản chép lệch thực tế thì `stale()` báo và các chốt `goal.stale_reports` / `ship.stale_reports` không cho mở việc
# mới / giao hàng cho tới khi `solid report sync`.

_released = {}


def released_version():
    """Phiên bản sản phẩm đã phát hành (config `release`: file phiên bản tại một ref của repo), hoặc None khi project không khai / không đọc được."""
    cfg = pool.config().get('release')
    if not cfg:
        return None
    key = json.dumps(cfg, sort_keys=True)
    if key not in _released:
        import subprocess
        v = None
        try:
            out = subprocess.run(['git', '-C', str(pool.ROOT / cfg['repo']), 'show', f"{cfg['ref']}:{cfg['file']}"], capture_output=True, text=True, timeout=10)
            if out.returncode == 0:
                m = re.search(r'"version"\s*:\s*"([^"]+)"', out.stdout) or re.search(r'^\s*(\d+(?:\.\d+)+)\s*$', out.stdout, re.M)
                v = m.group(1) if m else None
        except (OSError, subprocess.SubprocessError):
            v = None
        _released[key] = v
    return _released[key]


def goal_of(slug):
    """Việc (goal) gần nhất đã giao biên bản `slug`: dict goal hoặc None. Một lần giao có thể mang nhiều biên bản ("a,b")."""
    best = None
    base = pool.POOL / 'sessions'
    for d in sorted(base.iterdir()) if base.exists() else []:
        g = pool.read_json(d / 'goal.json')
        ship = (g or {}).get('ship') or {}
        if slug in [x.strip() for x in str(ship.get('report', '')).split(',')]:
            if best is None or str(ship.get('at', '')) >= str((best.get('ship') or {}).get('at', '')):
                best = g
    return best


def reality(slug, r):
    """Trạng thái thật của biên bản: đã phát hành (bản release có version <= bản đang nằm trên nhánh phát hành) → theo việc đã giao nó (đang sửa
    theo góp ý / chờ nghiệm thu / đang QC / đã nghiệm thu) → không dò được thì giữ điều đã ghi."""
    rel = released_version()
    if rel and r.get('kind') == 'release' and r.get('product') == pool.config()['project'] and r.get('version') and version_key(r['version']) <= version_key(rel):
        return 'RELEASED'
    g = goal_of(slug)
    if g:
        return 'REWORK' if g['status'] == 'IN_PROCESS' else g['status']
    return r.get('status')


def stale():
    """[(slug, điều đang ghi, thực tế)] của mọi biên bản có trường `status` lệch thực tế."""
    out = []
    for p in sorted(reports_dir().glob('*/report.json')):
        r = json.loads(p.read_text())
        real = reality(p.parent.name, r)
        if real and r.get('status') != real:
            out.append((p.parent.name, r.get('status'), real))
    return out


def sync():
    """Chép trạng thái thật vào report.json của mọi biên bản đang lệch rồi dựng lại từng cái. Trả về danh sách đã sửa."""
    fixed = stale()
    for slug, _, real in fixed:
        p = reports_dir() / slug / 'report.json'
        r = json.loads(p.read_text())
        r['status'] = real
        p.write_text(json.dumps(r, ensure_ascii=False, indent=1) + '\n')
        build_one(slug, strict=False)  # biên bản cũ viết theo luật cũ vẫn phải đổi được trạng thái
    if fixed:
        build_index()
    return fixed


def reports_dir():
    return pool.POOL / 'reports'


def esc(s):
    return html.escape(str(s if s is not None else ''), quote=True)


def rich(s):
    """Chữ thường → HTML: escape, rồi **đậm**, `code`, ==tô vàng==."""
    t = esc(s)
    t = re.sub(r'`([^`]+)`', r'<code>\1</code>', t)
    t = re.sub(r'\*\*([^*]+)\*\*', r'<b>\1</b>', t)
    t = re.sub(r'==([^=]+)==', r'<span class="hl">\1</span>', t)
    return t.replace('\n', '<br>')


def tone(t, default=''):
    return t if t in TONES else default


def fmt_num(v):
    if isinstance(v, float) and not v.is_integer():
        return f'{v:,.1f}'.replace(',', ' ') if abs(v) >= 100 else f'{v:.2f}'.rstrip('0').rstrip('.')
    return f'{int(v):,}'.replace(',', ' ') if isinstance(v, (int, float)) else esc(v)


# Thư mục của biên bản đang dựng: media_html kiểm bản WebM đi kèm mp4 (ensure_webm).
CUR_DIR = None


def ensure_webm(media_dir):
    """Mỗi video mp4 có thêm bản WebM (VP9) cạnh nó: trình duyệt không có bộ giải mã H.264 (Firefox trên Linux thiếu codec hệ thống…) vẫn phát
    được video trong biên bản (anh 2026-11-19: "spec thì không xem video đc"). Dựng một lần, lần sau thấy file mới hơn mp4 thì bỏ qua."""
    if not media_dir.is_dir():
        return
    for mp4 in media_dir.glob('*.mp4'):
        webm = mp4.with_suffix('.webm')
        if webm.exists() and webm.stat().st_mtime >= mp4.stat().st_mtime:
            continue
        r = subprocess.run(['ffmpeg', '-loglevel', 'error', '-y', '-i', str(mp4), '-c:v', 'libvpx-vp9', '-crf', '34', '-b:v', '0', '-row-mt', '1',
                            '-an', str(webm)], capture_output=True, text=True)
        if r.returncode:
            raise SystemExit(f'Không dựng được bản WebM của {mp4}: {r.stderr.strip()[-400:]}')


def media_html(items, base=''):
    out = []
    for m in items or []:
        src, cap = m.get('src', ''), m.get('caption', '')
        if re.search(r'\.(mp4|webm)$', src, re.I):
            alt = re.sub(r'\.mp4$', '.webm', src, flags=re.I)
            webm = f'<source src="{esc(alt)}" type="video/webm">' if alt != src and CUR_DIR and (CUR_DIR / alt).exists() else ''
            kind = 'video/webm' if src.lower().endswith('.webm') else 'video/mp4'
            body = f'<video controls muted loop playsinline preload="metadata">{webm}<source src="{esc(src)}" type="{kind}"></video>'
        else:
            body = f'<img src="{esc(src)}" alt="{esc(cap)}" loading="lazy">'
        out.append(f'<figure>{body}{f"<figcaption>{rich(cap)}</figcaption>" if cap else ""}</figure>')
    return f'<div class="media">{"".join(out)}</div>' if out else ''


# ---------- section ----------

def render_asks(sec):
    """Anh giao gì → nhận được gì. items: { id, ask, got, before, after, media: [], how, why: [{ option, note, pick }], proof: [] }.
    Nhìn thấy ngay: lời user (trích ngắn), thứ nhận được, trước → giờ, ảnh / video. `how` / `why` / `proof` nằm sau một cú bấm."""
    out = []
    for it in sec.get('items', []):
        ba = ''
        if it.get('before') or it.get('after'):
            ba = f'<div class="ba"><div class="was"><b>Trước</b>{rich(it.get("before", ""))}</div><div class="arrow">→</div><div class="now"><b>Giờ</b>{rich(it.get("after", ""))}</div></div>'
        why = ''.join(
            f'<div class="opt{" pick" if w.get("pick") else ""}"><div class="mark">{"✓" if w.get("pick") else "✕"}</div><div><strong>{rich(w.get("option"))}</strong><span>{rich(w.get("note", ""))}</span></div></div>'
            for w in it.get('why', []))
        proof = ''.join(f'<span class="pill">{rich(p)}</span>' for p in it.get('proof', []))
        more = ''.join(x for x in (
            f'<p>{rich(it["how"])}</p>' if it.get('how') else '',
            f'<div class="why">{why}</div>' if why else '',
            f'<div class="proof">{proof}</div>' if proof else '') if x)
        out.append(f'''<article class="card ask" id="{esc(it.get('id', ''))}">
  <div class="ask-top">
    <div class="ask-q"><span class="pill paper">{esc(it.get('tag', 'Anh nói'))}</span><blockquote>{rich(it.get('ask'))}</blockquote></div>
    <div class="ask-a"><span class="pill green">Anh được</span><h3>{rich(it.get('got'))}</h3>{ba}</div>
  </div>{f'<div class="ask-body">{media_html(it.get("media"))}</div>' if it.get('media') else ''}
  {f'<details class="more"><summary>Cách làm và vì sao</summary><div class="more-body">{more}</div></details>' if more else ''}
</article>''')
    return f'<div class="grid">{"".join(out)}</div>'


def delta(old, new, lower_better=True, unit=''):
    if old is None or new is None:
        return ''
    if old == new:
        return '<span class="delta same">không đổi</span>'
    diff = new - old
    pct = f' ({diff / old * 100:+.0f}%)' if old else ''
    # Chênh trong ±5% là nhiễu của phép đo (đo lặp trên cùng một bản đã dao động cỡ đó), không tô xanh / đỏ.
    noise = old and abs(diff / old) <= 0.05
    good = (diff < 0) == lower_better
    cls = 'same' if noise else ('good' if good else 'bad')
    return f'<span class="delta {cls}">{"+" if diff > 0 else "−"}{fmt_num(abs(round(diff, 2)))}{esc(unit)}{pct}</span>'


def render_metrics(sec):
    """So bản cũ / bản mới theo từng tính năng. features: [{ name, note, rows: [{ metric, unit, old, new, lower_better, note }] }].
    Mỗi chỉ số một thang riêng (không dùng chung trục). Dòng nào cũng phải đủ số cũ và số mới: thiếu thì đo trước khi ship, không ghi "chưa đo"."""
    old_l, new_l = esc(sec.get('old_label', 'Bản cũ')), esc(sec.get('new_label', 'Bản mới'))
    out = [f'<div class="legend"><span><i class="sw old"></i>{old_l}</span><span><i class="sw new"></i>{new_l}</span>'
           f'<span class="muted">{rich(sec.get("method", ""))}</span></div>']
    rows_tbl = []
    for f in sec.get('features', []):
        tiles = []
        for r in f.get('rows', []):
            unit, o, n = r.get('unit', ''), r.get('old'), r.get('new')
            if o is None or n is None:  # chỉ còn ở biên bản cũ: `lint` chặn dòng thiếu số ở mọi biên bản được ship từ 1.2
                tiles.append(f'<div class="metric"><h4>{esc(r["metric"])}</h4><div class="na">— {rich(r.get("note", ""))}</div></div>')
                rows_tbl.append((f['name'], r['metric'], '—', '—', r.get('note', '')))
                continue
            top = max(x for x in (o, n) if x is not None) or 1
            bars = ''
            for label, cls, v in (('Cũ', 'old', o), ('Mới', 'new', n)):
                w = max(1.5, v / top * 100)
                tip = f'{f["name"]} · {r["metric"]} · {"bản cũ" if cls == "old" else "bản mới"}: {fmt_num(v)} {unit}'
                bars += (f'<div class="bar-row" data-tip="{esc(tip)}"><span>{label}</span><div class="track"><div class="bar {cls}" style="width:{w:.1f}%"></div></div>'
                         f'<span class="val">{fmt_num(v)}<small> {esc(unit)}</small></span></div>')
            note = f'<div class="na">{rich(r["note"])}</div>' if r.get('note') else ''
            tiles.append(f'<div class="metric"><h4>{esc(r["metric"])} {delta(o, n, r.get("lower_better", True), unit and " " + unit)}</h4>{bars}{note}</div>')
            rows_tbl.append((f['name'], r['metric'], f'{fmt_num(o)} {unit}' if o is not None else '—', f'{fmt_num(n)} {unit}' if n is not None else '—', r.get('note', '')))
        note = f'<span class="muted" style="font-size:14px;font-weight:500">{rich(f["note"])}</span>' if f.get('note') else ''
        out.append(f'<div class="card feature"><h3>{rich(f["name"])} {note}</h3><div class="metrics">{"".join(tiles)}</div></div>')
    table = ''.join(f'<tr><td>{esc(a)}</td><td>{esc(b)}</td><td class="n">{esc(c)}</td><td class="n">{esc(d)}</td><td>{rich(e)}</td></tr>' for a, b, c, d, e in rows_tbl)
    out.append(f'<details class="table"><summary>Xem dạng bảng</summary><table><tr><th>Tính năng</th><th>Chỉ số</th><th>{old_l}</th><th>{new_l}</th><th>Ghi chú</th></tr>{table}</table></details>')
    return f'<div class="grid">{"".join(out)}</div>'


def render_flow(sec):
    """Chuỗi bước nối mũi tên. nodes: [{ n, title, text, tone }]; loops: ["chữ"…] hiện dưới chuỗi."""
    nodes = ''.join(f'<div class="node {tone(n.get("tone"))}"><span class="n">{esc(n.get("n", i + 1))}</span><b>{rich(n.get("title"))}</b><span>{rich(n.get("text", ""))}</span></div>'
                    for i, n in enumerate(sec.get('nodes', [])))
    loops = ''.join(f'<span class="pill paper">↺ {rich(x)}</span>' for x in sec.get('loops', []))
    return f'<div class="card"><div class="flow">{nodes}</div>{f"<div class=loop>{loops}</div>" if loops else ""}</div>'


def render_states(sec):
    return '<div class="states">' + ''.join(f'<div class="state" style="background:{esc(s.get("color", "#fff"))}"><b>{esc(s["name"])}</b><span>{rich(s.get("text", ""))}</span></div>'
                                           for s in sec.get('states', [])) + '</div>'


def render_arch(sec):
    """Sơ đồ kiến trúc theo tầng. layers: [{ name, tag, tone, boxes: [{ title, text, touch }] }] — touch = phần đợt này đụng tới."""
    out = []
    for layer in sec.get('layers', []):
        boxes = ''.join(f'<div class="box{" touch" if b.get("touch") else ""}"><b>{rich(b.get("title"))}</b>{rich(b.get("text", ""))}</div>' for b in layer.get('boxes', []))
        tag = f'<span class="pill {tone(layer.get("tone"), "sky")}">{esc(layer["tag"])}</span>' if layer.get('tag') else ''
        out.append(f'<div class="layer"><b>{tag}{rich(layer.get("name"))}</b><div class="boxes">{boxes}</div></div>')
    legend = '<div class="legend" style="margin-top:14px"><span><i class="sw" style="background:var(--sun-2)"></i>phần đợt này đụng tới</span></div>' if sec.get('legend', True) else ''
    return f'<div class="card"><div class="arch">{"".join(out)}</div>{legend}</div>'


def render_steps(sec):
    return '<div class="card"><div class="steps">' + ''.join(f'<div class="step"><div><b>{rich(s.get("title"))}</b><span>{rich(s.get("text", ""))}</span></div></div>' for s in sec.get('steps', [])) + '</div></div>'


def render_cards(sec):
    cols = {2: 'g2', 3: 'g3', 4: 'g4'}.get(sec.get('cols', 3), 'g3')
    out = []
    for c in sec.get('cards', []):
        badge = f'<span class="pill {tone(c.get("badge_tone"), "paper")}">{esc(c["badge"])}</span>' if c.get('badge') else ''
        big = f'<div style="font-size:40px;font-weight:800;letter-spacing:-.03em;line-height:1">{rich(c["big"])}</div>' if c.get('big') else ''
        out.append(f'<div class="card lift {tone(c.get("tone"))}">{badge}{big}<h3 style="margin:10px 0 6px">{rich(c.get("title"))}</h3><p style="font-weight:500">{rich(c.get("text", ""))}</p></div>')
    return f'<div class="grid {cols}">{"".join(out)}</div>'


def render_list(sec):
    return f'<div class="card {tone(sec.get("tone"))}"><ul class="list {esc(sec.get("style", ""))}">' + ''.join(f'<li><span>{rich(x)}</span></li>' for x in sec.get('items', [])) + '</ul></div>'


def render_gallery(sec):
    return media_html(sec.get('media'))


def render_html(sec):
    return sec.get('html', '')


def flow_facts():
    """Số đếm lúc dựng cho chữ `{khoá}` trong sơ đồ quy trình: chốt, bài học, số lần đã chặn — không ghi cứng con số nào vào sơ đồ."""
    s = gates_summary()
    from . import show
    return {'show_min': show.settings()['every_min'], 'gates': len(s['gates']) + s['n_checks'], 'gates_m': len(s['gates']), 'gates_c': s['n_checks'], 'blocked': s['blocked'], 'wrong': s['wrong'],
            'lessons': sum(1 for d in ('knowledge', 'mistakes') for _ in (pool.POOL / d).glob('[KMP]-*.md'))}


def render_chart(sec):
    """Flow chart quy trình của project: sơ đồ CHUNG của SOLID (`lib/flowchart.py`) + bản vá `workbench-pool/project/flow.json`; phần project
    đổi / thêm được viền xanh + ★. chart: loop | states | memory | qc. Dựng lại mỗi lượt nên số trong sơ đồ luôn là số đang chạy."""
    from . import flowchart
    patch = flowchart.load_patch(pool.POOL / 'project' / 'flow.json')
    name = sec.get('chart', 'loop')
    svg = flowchart.chart(name, patch, flow_facts())
    how = f'<details class="more"><summary>Giải thích</summary><div class="more-body"><p>{rich(sec["how"])}</p></div></details>' if sec.get('how') else ''
    base = '<a class="fc-base" href="#">Xem bản chung →</a>'
    return f'<div class="card chart">{svg}<div class="fc-foot">{flowchart.legend_html(bool(patch.get(name)))}{base}</div>{how}</div>'



# ---------- thẻ "flow đã làm gì" ----------

def dur(minutes):
    if minutes is None:
        return '—'
    h, m = divmod(int(minutes), 60)
    return f'{h} giờ {m:02d}' if h else f'{m} phút'


def flow_summary(r):
    from . import effect
    return effect.summary(r.get('sessions')) if r.get('sessions') else None


def flow_card(r):
    # Thẻ đầu biên bản: flow đã làm gì trong (các) phiên làm ra bản này. Số do máy đếm từ sổ sự kiện (lib/effect.py), kể cả lúc flow làm vướng.
    # Chữ trên thẻ viết cho người không theo dõi phiên: mỗi chuyện ba nhịp (đang làm gì → chuyện gì xảy ra → kết quả), chuyện giống nhau gộp ×N.
    from . import effect
    s = flow_summary(r)
    if not s or not s['sessions']:
        return ''
    n_block, n_oan = s['blocks_right'], s['blocks_oan']
    tiles = [
        ('green' if n_block else 'paper', n_block, 'lần chốt an toàn chặn một lệnh sai'),
        ('pink' if n_oan else 'paper', n_oan, 'lần chốt chặn nhầm — đã sửa chốt'),
        ('sky', len(s['recalled']), 'bài học cũ được đọc lại trước khi làm'),
        ('sun', s['new_mistakes'] + s['new_knowledge'], 'bài học mới ghi lại cho lần sau'),
    ]
    tiles_html = ''.join(f'<div class="ftile {t}"><b>{esc(v)}</b><span>{esc(label)}</span></div>' for t, v, label in tiles)
    # Dải "anh được nhìn": quãng dài nhất agent làm mà user không được nhìn gì, so với hạn của chốt cho xem sớm (lib/show.py). Đỏ khi vượt hạn —
    # biên bản phải nói thật cả khi flow thua (goal 0.19.2: 20 giờ không cho xem, trước khi có chốt này).
    seen_html = ''
    if s.get('unseen_max_min') is not None:
        # Chốt đồng hồ tắt (`show.enabled: false`): vẫn ghi con số thật, không tô đỏ theo một hạn không ai gác.
        on = s.get('show_enabled', True)
        over = on and s['unseen_max_min'] > s['show_every_min']
        tail = f' (hạn {esc(dur(s["show_every_min"]))}) · {s["shows"]} lần cho xem sớm · {len(s["show_blocks"])} lần bị chặn vì chưa cho xem' if on else f' · {s["shows"]} lần cho xem sớm'
        seen_html = (f'<div class="fseen {"bad" if over else "ok" if on else "plain"}"><b>{esc(dur(s["unseen_max_min"]))}</b>'
                     f'<span>quãng dài nhất tính theo đồng hồ mà anh không được nhìn gì{tail}</span></div>')
    KIND = {'oan': ('pink', 'Chặn nhầm'), 'right': ('green', 'Chặn đúng'), 'helped': ('sky', 'Nhờ bài học cũ')}

    def story(st):
        t, label = KIND[st['kind']]
        times = f'<span class="pill paper">×{st["count"]}</span>' if st['count'] > 1 else ''
        beats = ''.join(f'<div class="beat"><small>{esc(h)}</small>{rich(st.get(k, ""))}</div>' for h, k in (('Em đang', 'doing'), ('Thì', 'happened'), ('Kết quả', 'result')))
        return f'<div class="fstory"><div class="fkind"><span class="pill {t}">{label}</span>{times}</div><div class="beats">{beats}</div></div>'

    sts = effect.stories(s)
    head, rest = sts[:3], sts[3:]
    stories_html = ''.join(story(x) for x in head) + (f'<details class="more"><summary>Xem {len(rest)} chuyện còn lại</summary><div class="more-body">{"".join(story(x) for x in rest)}</div></details>' if rest else '')
    extra = [f'{dur(s["first_ship_min"])} từ lúc nhận việc tới lần giao đầu tiên', f'{s["ships"]} lần giao · {s["feedback"]} vòng góp ý',
             f'{s["trash_done"]}/{s["trash_total"]} thứ tạo ra để thử đã dọn', f'{s["stop_blocks"]} lần bị giữ lại khi định dừng lúc việc chưa xong',
             f'{s["compacts"]} lần được nhắc lại việc đang làm sau khi cuộc trò chuyện quá dài', f'gộp {len(s["fused"])} bài học trùng thay vì ghi hai lần']
    if s['qc_rounds']:
        extra.append(f'kiểm nặng {s["qc_rounds"]} vòng, bắt {len(s["qc_issues"])} lỗi')
    extra_html = ''.join(f'<span class="pill paper">{esc(x)}</span>' for x in extra)
    return f'''<section id="flow"><div class="card flowsum">
  <div class="fhead"><span class="pill ink">Máy tự đếm</span><h2>Cách làm việc này đã <span class="hl">giúp gì, vướng gì</span></h2></div>
  <div class="ftiles">{tiles_html}</div>
  {seen_html}
  {f'<div class="fstories">{stories_html}</div>' if sts else ''}
  <details class="more"><summary>Số khác</summary><div class="more-body proof">{extra_html}</div></details>
</div></section>'''


# ---------- luật của biên bản: ngắn, và chỉ ghi thứ đã xong ----------

WORDS_MAX = 330   # chữ nhìn thấy ngay (không tính phần sau cú bấm và thẻ flow): đọc hết trong khoảng ba phút
MORE_MAX = 450    # chữ nằm sau các cú bấm "Cách làm và vì sao"
OPEN_RE = re.compile(r'chưa (?:kiểm|đo|chạy|thử|xong|chắc|làm|rõ)|cần anh quyết|anh quyết\b|nên biết|còn mở|sẽ làm sau|để sau|tạm thời|chưa kiểm chứng', re.I)
HIDDEN = {'how', 'why', 'proof'}


def texts(node, hidden=False, quoted=False):
    """Mọi chuỗi chữ trong report.json → (chuỗi, nằm sau cú bấm?, là lời user chép nguyên văn?). Bỏ khoá kỹ thuật (id, type, src, tone…)."""
    if isinstance(node, str):
        yield node, hidden, quoted
    elif isinstance(node, list):
        for x in node:
            yield from texts(x, hidden, quoted)
    elif isinstance(node, dict):
        for k, v in node.items():
            if k in ('id', 'type', 'src', 'tone', 'badge_tone', 'nav', 'style', 'color', 'status', 'kind', 'date', 'sessions', 'html', 'unit', 'version', 'prev', 'product', 'chart'):
                continue
            yield from texts(v, hidden or k in HIDDEN, quoted or k == 'ask')


def lint(r):
    """Biên bản nghiệm thu = thứ ĐÃ XONG, đọc trong ba phút. Trả list lỗi; `build_one` dừng khi có lỗi."""
    seen = more = 0
    out = []
    for t, hidden, quoted in texts({k: r.get(k) for k in ('title', 'tagline', 'stats', 'sections')}):
        n = len(re.sub(r'[*=`]', '', t).split())
        seen, more = (seen, more + n) if hidden else (seen + n, more)
        m = None if quoted else OPEN_RE.search(t)  # lời user chép nguyên văn (`ask`) không phải việc dở của agent
        if m:
            out.append(f'việc còn mở trong biên bản ("{m.group(0)}"): "{t[:90]}" — làm cho xong, hoặc hỏi user ngay trong phiên (`solid goal block`), không ghi vào biên bản')
    if seen > WORDS_MAX:
        out.append(f'{seen} chữ nhìn thấy ngay (tối đa {WORDS_MAX}) — cắt chữ, thay bằng ảnh / số')
    if more > MORE_MAX:
        out.append(f'{more} chữ sau các cú bấm (tối đa {MORE_MAX})')
    for sec in r.get('sections', []):
        if sec.get('type') == 'html':
            out.append('section kiểu `html` không được soát chữ — dùng kiểu có sẵn')
        for f in sec.get('features', []) if sec.get('type') == 'metrics' else []:
            out += [f'số đo "{f["name"]} · {row["metric"]}" thiếu bản cũ hoặc bản mới — đo cho đủ, hoặc bỏ dòng này' for row in f.get('rows', []) if row.get('old') is None or row.get('new') is None]
    out += missing_metrics(r)
    return out, seen, more


def missing_metrics(r):
    """Số đo project bắt buộc cho mọi biên bản phát hành (`report.required_metrics` trong `workbench-pool/config.json`): mỗi mục
    { "feature": regex tên tính năng đo, "row": regex tên dòng số đo, "why": lời thường }. Biên bản `kind: release` thiếu → lỗi.
    Vì sao có: user 2026-11-21 hỏi vì sao từ khi làm SOLID chưa bản nào đo GPU lúc agent đang làm việc dù spec biên bản bắt buộc số đo thật."""
    if r.get('kind') != 'release':
        return []
    feats = [f for sec in r.get('sections', []) if sec.get('type') == 'metrics' for f in sec.get('features', [])]
    out = []
    for need in pool.config().get('report', {}).get('required_metrics', []):
        ok = any(re.search(need['feature'], f.get('name', ''), re.I) and any(re.search(need.get('row', '.'), row.get('metric', ''), re.I) for row in f.get('rows', [])) for f in feats)
        if not ok:
            out.append(f'biên bản phát hành thiếu số đo bắt buộc "{need["feature"]}" (dòng "{need.get("row", ".")}"): {need["why"]}')
    return out


RENDER = {'asks': render_asks, 'metrics': render_metrics, 'flow': render_flow, 'chart': render_chart, 'states': render_states, 'arch': render_arch, 'steps': render_steps,
          'cards': render_cards, 'list': render_list, 'gallery': render_gallery, 'html': render_html}

SCRIPT = '''<script>
(() => {
  const tip = document.createElement('div'); tip.className = 'tip'; document.body.append(tip);
  document.addEventListener('pointermove', (e) => { const t = e.target.closest('[data-tip]'); if (!t) return tip.classList.remove('on');
    tip.textContent = t.dataset.tip; tip.classList.add('on'); const r = tip.getBoundingClientRect();
    tip.style.left = Math.min(innerWidth - r.width - 8, e.clientX + 14) + 'px'; tip.style.top = Math.max(8, e.clientY - r.height - 12) + 'px'; });
  const lb = document.createElement('div'); lb.className = 'lb'; lb.innerHTML = '<img alt="">'; document.body.append(lb);
  document.addEventListener('click', (e) => { const img = e.target.closest('figure img'); if (img) { lb.firstChild.src = img.src; lb.classList.add('on'); } else if (e.target.closest('.lb')) lb.classList.remove('on'); });
  document.addEventListener('keydown', (e) => e.key === 'Escape' && lb.classList.remove('on'));
  const links = [...document.querySelectorAll('.top nav a')];
  const io = new IntersectionObserver((es) => { for (const x of es) if (x.isIntersecting) for (const a of links) a.classList.toggle('on', a.getAttribute('href') === '#' + x.target.id); }, { rootMargin: '-30% 0px -60% 0px' });
  document.querySelectorAll('section[id]').forEach((s) => io.observe(s));
  for (const b of document.querySelectorAll('.filters button')) b.addEventListener('click', () => { for (const x of document.querySelectorAll('.filters button')) x.classList.toggle('on', x === b);
    for (const c of document.querySelectorAll('.entry')) c.style.display = b.dataset.kind === 'all' || c.dataset.kind === b.dataset.kind ? '' : 'none'; });
})();
</script>'''

DECO = ('<svg class="deco" style="right:-22px;bottom:-26px" width="158" height="128" viewBox="0 0 210 170" fill="none" stroke="#141414" stroke-width="3">'
        '<rect x="96" y="14" width="78" height="78" rx="6" fill="#6BBF59"/><path d="M20 150 L96 60 L150 150 Z" fill="#5B7CFA"/><circle cx="170" cy="130" r="30" fill="#FF5A4E"/>'
        '<path d="M8 40h60M38 10v60" stroke-width="3"/></svg>')


def page(title, body, assets):
    return f'''<!doctype html>
<html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title><link rel="stylesheet" href="{assets}/solid.css"></head>
<body><div class="wrap">{body}</div>{SCRIPT}</body></html>
'''


def load(slug):
    p = reports_dir() / slug / 'report.json'
    if not p.exists():
        raise SystemExit(f'Không có {p}. Tạo: solid report new {slug} --title "…" --version "…"')
    return json.loads(p.read_text())


def stat_cards(stats):
    out = []
    for i, s in enumerate(stats or []):
        t = tone(s.get('tone'), ('sun', 'sky', 'green', 'pink')[i % 4])
        unit = f'<small>{esc(s["unit"])}</small>' if s.get('unit') else ''
        out.append(f'<div class="card stat {t}"><b>{rich(s.get("value"))}{unit}</b><span>{rich(s.get("label"))}</span></div>')
    return ''.join(out)


def build_one(slug, strict=True):
    global CUR_DIR
    r = load(slug)
    CUR_DIR = reports_dir() / slug
    ensure_webm(CUR_DIR / 'media')
    errs, seen, more = lint(r)
    if errs and strict:
        raise SystemExit(f'Biên bản {slug} chưa đạt luật "ngắn, chỉ ghi thứ đã xong":\n- ' + '\n- '.join(errs))
    # Dựng lại cả sổ không được chết vì biên bản cũ của phiên khác: vẫn dựng, in rõ nó đang vi phạm gì (phiên đó ship lần tới sẽ bị chặn).
    print(f'  {slug}: {seen} chữ nhìn thấy ngay · {more} chữ sau cú bấm' + (f' · VI PHẠM LUẬT BIÊN BẢN ({len(errs)}): ' + ' | '.join(errs) if errs else ''))
    secs = [s for s in r.get('sections', []) if s.get('type') in RENDER]
    for i, s in enumerate(secs):
        s.setdefault('id', f's{i + 1}')
    card = flow_card(r)
    nav = ('<a href="#flow">Flow</a>' if card else '') + ''.join(f'<a href="#{esc(s["id"])}">{esc(s.get("nav") or s.get("title", ""))}</a>' for s in secs)
    real = reality(slug, r)
    label, cls = STATUS.get(real, (real or '', ''))
    prev = f'<span class="pill paper">so với {esc(r["prev"])}</span>' if r.get('prev') else ''
    body = [f'<div class="top"><a class="back" href="../../../index.html" title="Về sổ">←</a><nav>{nav}</nav><span class="ver">{esc(r.get("product", ""))} {esc(r.get("version", ""))}</span></div>',
            f'''<header class="hero"><div class="card main">{f'<div class="stamp {cls}">{esc(label)}</div>' if label else ''}{DECO}
  <div class="meta"><span class="pill sun">Biên bản nghiệm thu</span><span class="pill">{esc(r.get("product", ""))} {esc(r.get("version", ""))}</span>{prev}<span class="pill paper">{esc(r.get("date", ""))}</span></div>
  <h1>{rich(r.get("title"))}</h1><p class="tag">{rich(r.get("tagline", ""))}</p>{accept_button(slug) if real in ACCEPTABLE else ''}</div>
  <div class="stats">{stat_cards(r.get("stats"))}</div></header>''', card]
    for i, s in enumerate(secs):
        lead = f'<p>{rich(s["lead"])}</p>' if s.get('lead') else ''
        body.append(f'<section id="{esc(s["id"])}"><div class="sec-head"><div class="sec-num">{i + 1}</div><h2>{rich(s.get("title", ""))}</h2>{lead}</div>{RENDER[s["type"]](s)}</section>')
    body.append(f'<footer><span>Sinh bởi SOLID {esc(pool.VERSION)} · nguồn: <code>workbench-pool/reports/{esc(slug)}/report.json</code></span><a href="../../../index.html">← Về sổ</a></footer>')
    out = reports_dir() / slug / 'index.html'
    out.write_text(page(f'{r.get("product", "")} {r.get("version", "")} · Biên bản nghiệm thu', '\n'.join(body), '../_assets'))
    return out


def accept_button(slug):
    """Nút cho anh đóng việc ngay trên biên bản, không chạy QC (.solid/book-server.py)."""
    return f'''<div class="accept"><button class="btn" type="button" data-slug="{esc(slug)}">OK rồi, đóng việc này</button>
  <span class="accept-note">Đóng luôn, không chạy QC.</span></div>
<script>
(() => {{
  const button = document.querySelector('.accept button'), note = document.querySelector('.accept-note');
  button.addEventListener('click', async () => {{
    button.disabled = true; note.textContent = 'Đang đóng việc…';
    try {{
      const res = await fetch('http://127.0.0.1:{BOOK_SERVER_PORT}/api/accept', {{ method: 'POST', headers: {{ 'Content-Type': 'text/plain' }},
        body: JSON.stringify({{ slug: button.dataset.slug }}) }});
      const out = await res.json();
      if (!out.ok) throw new Error(out.message);
      note.textContent = 'Đã đóng việc.' + (out.trash_left?.length ? ' Agent còn phải dọn: ' + out.trash_left.join('; ') : '');
      setTimeout(() => location.reload(), 1200);
    }} catch (error) {{
      button.disabled = false;
      note.textContent = error instanceof TypeError ? 'Không gọi được service của nút (book-server.py chưa chạy?)' : error.message;
    }}
  }});
}})();
</script>'''


def version_key(v):
    return [int(x) if x.isdigit() else x for x in re.findall(r'\d+|[^\d.]+', str(v))]


def build_index():
    """Quyển sổ ở thư mục gốc: mọi biên bản, mới nhất trước, lọc theo loại."""
    items = []
    for p in sorted(reports_dir().glob('*/report.json')):
        r = json.loads(p.read_text())
        items.append((p.parent.name, r))
    items.sort(key=lambda x: (x[1].get('date', ''), version_key(x[1].get('version', ''))), reverse=True)
    kinds = {'handover': 'Bàn giao', 'release': 'Bản phát hành', 'workflow': 'Cách làm việc'}
    cards = []
    for i, (slug, r) in enumerate(items):
        real = reality(slug, r)
        label, cls = STATUS.get(real, (real or '', ''))
        band = ('sun', 'sky', 'pink', 'green', 'lilac')[i % 5]
        mini = ''.join(f'<span class="pill paper">{rich(s.get("value"))}{" " + esc(s["unit"]) if s.get("unit") else ""} {rich(s.get("label"))}</span>' for s in (r.get('stats') or [])[:3])
        fs = flow_summary(r)
        if fs and fs['sessions']:  # flow của bản này, nhìn từ ngoài sổ
            mini += (f'<span class="pill ink">{fs["blocks_right"]} lần chặn đúng · {fs["blocks_oan"]} lần chặn nhầm · {len(fs["recalled"])} bài học đọc lại · '
                     f'{fs["new_mistakes"] + fs["new_knowledge"]} bài học mới</span>')
        cards.append(f'''<a class="card entry lift" data-kind="{esc(r.get('kind', 'release'))}" href="workbench-pool/reports/{esc(slug)}/index.html">
  <div class="band card {band}" style="border:0;border-bottom:var(--line);border-radius:0;box-shadow:none"><b>{esc(r.get('version', ''))}</b><span class="pill {'green' if cls else 'paper'}">{esc(label)}</span></div>
  <div class="body"><span class="kicker">{esc(r.get('product', ''))} · {esc(kinds.get(r.get('kind'), r.get('kind', '')))} · {esc(r.get('date', ''))}</span><h3>{rich(r.get('title'))}</h3>
  <p style="font-weight:500">{rich(r.get('tagline', ''))}</p><div class="mini">{mini}</div></div><span class="btn go">Mở biên bản →</span></a>''')
    gs = gates_summary()
    gates_card = (f'<a class="card lift gates-link {"" if not gs["errors"] else "pink"}" href="workbench-pool/reports/_gates/index.html"><div><span class="pill ink">Chốt tự động</span>'
                  f'<h3><span class="hl">{len(gs["gates"]) + gs["n_checks"]} chốt</span> đang gác: {len(gs["gates"])} từ sai lầm cũ, {gs["n_checks"]} dựng sẵn</h3>'
                  f'<p>Chúng chạy khi nào, chặn gì, đã chặn bao nhiêu lần. Sinh từ thứ đang chạy, tự cập nhật mỗi lượt.{"" if not gs["errors"] else " CÓ CHỐT ĐANG ĐỎ."}</p></div>'
                  f'<span class="btn go">Xem các chốt →</span></a>')
    cfg = pool.config()
    filters = '<div class="filters"><button class="on" data-kind="all">Tất cả</button>' + ''.join(f'<button data-kind="{k}">{v}</button>' for k, v in kinds.items()) + '</div>'
    body = f'''<header class="card cover"><div class="spiral">{'<i></i>' * 9}</div>{DECO}
  <div class="meta" style="display:flex;gap:8px;flex-wrap:wrap;margin-top:14px"><span class="pill sun">Sổ nghiệm thu</span><span class="pill">{esc(cfg['project'])}</span><span class="pill paper">{len(items)} biên bản</span></div>
  <h1>Mỗi lần ship, <span class="hl">một trang</span> để anh nghiệm thu.</h1>
  <p class="tag" style="font-size:19px;font-weight:500;max-width:640px">Mỗi trang đọc trong ba phút: anh giao gì, nhận được gì, bản mới khác bản cũ ở đâu.</p></header>
{gates_card}
<section><div class="sec-head" style="justify-content:space-between"><h2>Các biên bản</h2>{filters}</div><div class="book">{''.join(cards) or '<div class="card">Chưa có biên bản nào.</div>'}</div></section>
<footer><span>Sinh bởi SOLID {esc(pool.VERSION)} · <code>python3 .solid/solid.py report build</code></span></footer>'''
    out = pool.ROOT / 'index.html'
    out.write_text(page(f"{cfg['project']} · Sổ nghiệm thu", body, 'workbench-pool/reports/_assets'))
    return out


# ---------- trang "Chốt tự động": mọi cổng sai lầm + mọi chốt dựng sẵn, sinh từ đúng thứ đang chạy ----------

EDITS = ('Write', 'Edit', 'MultiEdit', 'NotebookEdit')
SUBAGENTS = ('Agent', 'Task', 'Workflow')


def gate_trigger(rule):
    """Lúc luật này chạy, bằng lời thường — suy từ regex `tool` của chính luật."""
    t = rule.get('tool', '.*')
    hit = lambda names: any(re.fullmatch(t, n) for n in names)
    parts = [label for names, label in ((('Bash',), 'lệnh terminal'), (EDITS, 'lần sửa file'), (('Read',), 'lần đọc file'), (SUBAGENTS, 'lần gọi agent phụ')) if hit(names)]
    if len(parts) == 4 or not parts:
        return 'Trước mọi thao tác'
    return 'Trước mỗi ' + ', '.join(parts)


def gate_stats():
    """id cổng → (số lần đã chặn, trong đó chặn nhầm), gộp mọi phiên."""
    from . import effect
    out = {}
    for d in sorted((pool.POOL / 'sessions').glob('*/')):
        sess = effect.session_of(d.name)
        if not sess:
            continue
        evs = sess.events()
        oan = {e.get('block') for e in evs if e['kind'] == 'gate_oan'}
        for i, e in enumerate(evs):
            if e['kind'] == 'gate_block':
                for g in e.get('gates', []):
                    n, w = out.get(g, (0, 0))
                    out[g] = (n + 1, w + (1 if i in oan else 0))
    return out


def gates_summary():
    from . import checks, effect, gates
    gs = [g for g in gates.load() if not g.get('disabled')]
    _, errs = gates.selftest()
    errs += checks.selftest()
    stats = gate_stats()
    tests = sum(len(g.get('tests', [])) for g in gs)
    blocked = sum(stats.get(g['id'], (0, 0))[0] for g in gs)
    wrong = sum(stats.get(g['id'], (0, 0))[1] for g in gs)
    return {'gates': gs, 'errors': errs, 'stats': stats, 'tests': tests, 'blocked': blocked, 'wrong': wrong, 'checks': checks.by_moment(), 'n_checks': len(checks.CHECKS)}


def build_gates():
    """`workbench-pool/reports/_gates/index.html`. Không có nội dung viết tay: cổng đọc từ `mistakes/gates/*.json`, chốt dựng sẵn từ `lib/checks.py`
    (sổ này bị `checks.selftest` ép khớp với mã nguồn), số lần chặn từ sổ sự kiện các phiên. Hook dựng lại mỗi lượt (`refresh`)."""
    from . import effect, gates
    s = gates_summary()
    green = not s['errors']
    cards = []
    for g in s['gates']:
        rules = g.get('rules', [])
        trig = sorted({gate_trigger(r) for r in rules}) or ['Trước mọi thao tác']
        n, w = s['stats'].get(g['id'], (0, 0))
        tb = sum(t['expect'] == 'block' for t in g.get('tests', [])); ta = len(g.get('tests', [])) - tb
        bad = [e for e in s['errors'] if e.startswith(g['id'])]
        o = effect.origin(g['id'])
        tech = ''.join(f'<li>{rich(r.get("message", ""))}</li>' for r in rules) or f'<li>{rich(g.get("title", ""))} (kiểm bằng mã: <code>{esc(g.get("py", ""))}</code>)</li>'
        cards.append(f'''<article class="card gate">
  <div class="gtop">{"".join(f'<span class="pill sky">{esc(t)}</span>' for t in trig)}<span class="pill {'green' if not bad else 'red'}">{'đang xanh' if not bad else 'ĐANG ĐỎ'}</span><code>{esc(g["id"])}</code></div>
  <h3>{rich(g.get("plain") or g.get("title", ""))}</h3>
  <div class="gnums"><span><b>{n}</b> lần đã chặn{f" · {w} lần nhầm, đã sửa" if w else ""}</span><span><b>{tb}</b> ví dụ phải chặn · <b>{ta}</b> ví dụ phải cho qua</span></div>
  <details class="more"><summary>Sinh ra từ đâu, chặn chính xác cái gì</summary><div class="more-body"><p><b>Sự cố gốc:</b> {rich(o.get("title", ""))}{f" · đã gặp {esc(o['seen'])} lần" if str(o.get("seen", "1")) != "1" else ""}</p><ul class="list">{tech}</ul></div></details>
</article>''')
    moments = [(label, items) for label, items in s['checks'] if items]
    strip = ''.join(f'<div class="node {t}"><span class="n">{len(items) + (len(s["gates"]) if i == 0 else 0)}</span><b>{esc(label)}</b></div>'
                    for i, ((label, items), t) in enumerate(zip(moments, ('sun', 'sky', 'paper', 'pink', 'green', 'lilac', 'paper', 'sun'))))
    built = ''.join(f'<div class="card"><h3>{esc(label)}</h3><ul class="list">{"".join(f"<li><span>{rich(text)} <code>{esc(cid)}</code></span></li>" for cid, text in items)}</ul></div>' for label, items in moments)
    total = len(s['gates']) + s['n_checks']
    red = '' if green else '<div class="card pink"><h3>Có chốt đang đỏ</h3><ul class="list">' + ''.join(f'<li><span>{esc(e)}</span></li>' for e in s['errors']) + '</ul></div>'
    body = f'''<div class="top"><a class="back" href="../../../index.html" title="Về sổ">←</a><nav><a href="#khi">Khi nào</a><a href="#baihoc">Từ sai lầm cũ</a><a href="#dungsan">Dựng sẵn</a></nav><span class="ver">dựng lúc {esc(pool.now()[:16])}</span></div>
<header class="hero"><div class="card main">{DECO}
  <div class="meta"><span class="pill sun">Chốt tự động</span><span class="pill">{esc(pool.config()["project"])}</span><span class="pill paper">sinh từ thứ đang chạy</span></div>
  <h1><span class="hl">{total} chốt</span> đang gác</h1><p class="tag">Máy tự chặn, không phụ thuộc agent có nhớ luật hay không. Trang này không viết tay: nó đọc thẳng file chốt và mã của bộ máy, và tự dựng lại mỗi lượt.</p></div>
  <div class="stats"><div class="card stat sun"><b>{len(s["gates"])}</b><span>chốt sinh ra từ sai lầm cũ</span></div><div class="card stat sky"><b>{s["n_checks"]}</b><span>chốt dựng sẵn trong bộ máy</span></div>
  <div class="card stat {'green' if green else 'pink'}"><b>{s["tests"]}</b><span>ví dụ kiểm, {'đang qua hết' if green else f'{len(s["errors"])} lỗi'}</span></div><div class="card stat pink"><b>{s["blocked"]}</b><span>lần đã chặn{f", {s['wrong']} lần nhầm" if s["wrong"] else ""}</span></div></div></header>
{red}
<section id="khi"><div class="sec-head"><div class="sec-num">1</div><h2>Chúng chạy khi nào</h2></div><div class="card"><div class="flow">{strip}</div></div></section>
<section id="baihoc"><div class="sec-head"><div class="sec-num">2</div><h2>Chốt sinh ra từ sai lầm cũ</h2><p>Chạy trước mỗi thao tác của agent. Sai một lần là có một chốt.</p></div><div class="grid g2">{"".join(cards)}</div></section>
<section id="dungsan"><div class="sec-head"><div class="sec-num">3</div><h2>Chốt dựng sẵn trong bộ máy</h2></div><div class="grid g2">{built}</div></section>
<footer><span>Sinh bởi SOLID {esc(pool.VERSION)} · nguồn: <code>workbench-pool/mistakes/gates/*.json</code> + <code>.solid/lib/checks.py</code> · tự dựng lại mỗi khi anh gửi tin nhắn và mỗi khi agent dừng lượt</span><a href="../../../index.html">← Về sổ</a></footer>'''
    out = reports_dir() / '_gates' / 'index.html'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page(f"{pool.config()['project']} · Chốt tự động", body, '../_assets'))
    return out


def refresh():
    """Hook gọi mỗi lượt: trang chốt + quyển sổ luôn khớp với file chốt và mã hiện tại, kể cả khi ai đó sửa cổng bằng tay."""
    sync_assets()
    build_gates()
    build_index()


def sync_assets():
    src, dst = pool.ENGINE / 'template' / 'report', reports_dir() / '_assets'
    dst.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dst, dirs_exist_ok=True)


def new(slug, title, version, kind='handover'):
    if not slug or not re.fullmatch(r'[a-z0-9][a-z0-9.\-]*', slug):
        raise SystemExit('slug chỉ gồm chữ thường, số, dấu chấm, gạch nối (vd app-0.19.1)')
    d = reports_dir() / slug
    if (d / 'report.json').exists():
        raise SystemExit(f'Đã có {d}/report.json')
    (d / 'media').mkdir(parents=True, exist_ok=True)
    sample = json.loads((pool.ENGINE / 'template' / 'report' / 'report.sample.json').read_text())
    sample.update({'title': title or sample['title'], 'version': version or sample['version'], 'kind': kind, 'date': pool.today(), 'product': pool.config()['project']})
    pool.write_json(d / 'report.json', sample)
    print(f'Đã tạo {d}/report.json — sửa nội dung, để ảnh/video vào media/, rồi `solid report build {slug}`.')


def build(slug=None, strict=()):
    """Dựng một biên bản (đúng luật mới qua) hoặc cả sổ (`strict`: các slug bắt buộc đúng luật — biên bản đang được ship)."""
    sync_assets()
    slugs = [slug] if slug else [p.parent.name for p in sorted(reports_dir().glob('*/report.json'))]
    for s in slugs:
        print(f'biên bản: {build_one(s, strict=bool(slug) or s in strict)}')
    print(f'chốt: {build_gates()}')
    print(f'sổ: {build_index()}')
