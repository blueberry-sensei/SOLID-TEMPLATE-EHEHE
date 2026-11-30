"""SOLID · flowchart: MỘT bộ vẽ flow chart (SVG) cho cả bài thiết kế chung và trang quy trình của từng project.

Sơ đồ là dữ liệu: nút đặt trên lưới (cột, hàng — số thực được), cạnh đi vuông góc. Bốn sơ đồ CHUNG nằm ở `CHARTS` (không nhắc project nào).
Project không vẽ lại: nó VÁ sơ đồ chung bằng `workbench-pool/project/flow.json` — đổi chữ của nút, thêm nút / cạnh, thêm ghi chú — và mọi thứ
project đổi hay thêm được viền xanh + dấu ★, nên nhìn là biết cây của project khác cây chung ở đâu.

  spec  = { title, node: [w, h], gap: [x, y], nodes: [...], edges: [...], bands: [...] }
  nút   = { id, at: [cột, hàng], kind: step | decision | start | end | lane, title, sub, tone, w, h, mark }
  cạnh  = { from, to, out: t|b|l|r, in: t|b|l|r, out_shift, in_shift (px dọc cạnh), via: [[cột, hàng]…], label, lpos: [cột, hàng], tone: ink|red|blue|green, dash }
  băng  = { label, box: [cột0, hàng0, cột1, hàng1], tone }
  vá    = { nodes: { id: {…} }, add_nodes: [...], add_edges: [...], drop_edges: [[from, to]…], bands: [...], notes: ["…"], node, gap }
Chữ trong sơ đồ nhận `{khoá}` từ `facts` (số chốt, số bài học… đếm lúc dựng) — sơ đồ không ghi cứng con số nào.
"""
import copy
import html
import json

INK, PAPER, PAPER2, SUN, RED, SKY, BLUE, GREEN, PINK, LILAC = '#141414', '#FFF4E0', '#FFE9C2', '#FFD60A', '#FF5A4E', '#7BD3EA', '#5B7CFA', '#BFE8B3', '#FF9EC4', '#B9A7FF'
TONES = {'paper': PAPER, 'paper2': PAPER2, 'sun': SUN, 'sky': SKY, 'green': GREEN, 'pink': PINK, 'lilac': LILAC, 'white': '#FFFFFF', 'red': '#FFC2BC'}
EDGE = {'ink': INK, 'red': RED, 'blue': BLUE, 'green': '#2E9E4F'}
MONO = 'JetBrains Mono, ui-monospace, Menlo, monospace'


def esc(s):
    return html.escape(str(s), quote=True)


def wrap(text, n):
    out, cur = [], ''
    for w in str(text).split():
        if cur and len(cur) + 1 + len(w) > n:
            out.append(cur)
            cur = w
        else:
            cur = f'{cur} {w}'.strip()
    return out + ([cur] if cur else [])


def fill_facts(node, facts):
    """Thay `{khoá}` trong mọi chuỗi của spec bằng số đếm lúc dựng."""
    if isinstance(node, str):
        for k, v in (facts or {}).items():
            node = node.replace('{' + k + '}', str(v))
        return node
    if isinstance(node, list):
        return [fill_facts(x, facts) for x in node]
    if isinstance(node, dict):
        return {k: fill_facts(v, facts) for k, v in node.items()}
    return node


def patched(spec, patch):
    """Sơ đồ chung + bản vá của project. Nút project đổi chữ hoặc thêm mới mang mark='project' (viền xanh + ★)."""
    s = copy.deepcopy(spec)
    if not patch:
        return s
    for k in ('node', 'gap', 'title'):
        if k in patch:
            s[k] = patch[k]
    by_id = {n['id']: n for n in s['nodes']}
    for nid, change in patch.get('nodes', {}).items():
        if nid not in by_id:
            raise SystemExit(f'flow.json: sơ đồ "{spec.get("title")}" không có nút "{nid}" — bản vá của project phải bám vào nút của sơ đồ chung')
        by_id[nid].update(change)
        if any(k in change for k in ('title', 'sub')):
            by_id[nid].setdefault('mark', 'project')
    for n in patch.get('add_nodes', []):
        s['nodes'].append({'mark': 'project', **n})
    drop = {tuple(x) for x in patch.get('drop_edges', [])}
    s['edges'] = [e for e in s['edges'] if (e['from'], e['to']) not in drop] + [{'mark': 'project', **e} for e in patch.get('add_edges', [])]
    s['bands'] = s.get('bands', []) + [{'mark': 'project', **b} for b in patch.get('bands', [])]
    return s


def render(spec, facts=None):
    spec = fill_facts(spec, facts)
    W, H = spec.get('node', [150, 66])
    gx, gy = spec.get('gap', [34, 54])
    px, py = spec.get('pad', [26, 30])
    cx = lambda c: px + c * (W + gx) + W / 2
    cy = lambda r: py + r * (H + gy) + H / 2
    nodes = {n['id']: n for n in spec['nodes']}

    def size(n):
        return n.get('w', W), n.get('h', H * (1.28 if n.get('kind') == 'decision' else 1))

    def anchor(n, side, shift=0):
        # shift: dời điểm bám dọc theo cạnh (px) — hai mũi tên cùng vào một cạnh không chồng lên nhau
        w, h = size(n)
        x, y = cx(n['at'][0]), cy(n['at'][1])
        return {'t': (x + shift, y - h / 2), 'b': (x + shift, y + h / 2), 'l': (x - w / 2, y + shift), 'r': (x + w / 2, y + shift)}[side]

    def sides(a, b):
        (ac, ar), (bc, br) = a['at'], b['at']
        if abs(ar - br) < 0.01:
            return ('r', 'l') if bc > ac else ('l', 'r')
        if abs(ac - bc) < 0.01:
            return ('b', 't') if br > ar else ('t', 'b')
        return ('r', 't') if br > ar else ('r', 'b')

    out, xs, ys = [], [], []

    # băng nền (vùng gom nhóm: "phòng kín", "bộ máy"…)
    for b in spec.get('bands', []):
        c0, r0, c1, r1 = b['box']
        x0, y0 = cx(c0) - W / 2 - 14, cy(r0) - H / 2 - 30
        x1, y1 = cx(c1) + W / 2 + 14, cy(r1) + H / 2 + 14
        stroke = BLUE if b.get('mark') == 'project' else INK
        out.append(f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{x1 - x0:.1f}" height="{y1 - y0:.1f}" rx="18" fill="{TONES.get(b.get("tone"), PAPER2)}" fill-opacity=".55" stroke="{stroke}" stroke-width="2.5" stroke-dasharray="7 6"/>'
                   f'<text x="{x0 + 14:.1f}" y="{y0 + 19:.1f}" font-size="10.5" font-weight="800" letter-spacing="1.4" fill="{stroke}">{esc(b["label"].upper())}</text>')
        xs += [x0, x1]
        ys += [y0, y1]

    # cạnh (vẽ trước nút: đầu mũi tên dừng ngay mép nút)
    labels = []
    for e in spec['edges']:
        a, b = nodes[e['from']], nodes[e['to']]
        so, si = sides(a, b)
        so, si = e.get('out', so), e.get('in', si)
        S, E = anchor(a, so, e.get('out_shift', 0)), anchor(b, si, e.get('in_shift', 0))
        pts = [S]
        if e.get('via'):
            pts += [(cx(c), cy(r)) for c, r in e['via']]
        elif so in 'lr' and si in 'lr':
            if abs(S[1] - E[1]) > 0.5:
                mx = (S[0] + E[0]) / 2
                pts += [(mx, S[1]), (mx, E[1])]
        elif so in 'tb' and si in 'tb':
            if abs(S[0] - E[0]) > 0.5:
                my = (S[1] + E[1]) / 2
                pts += [(S[0], my), (E[0], my)]
        elif so in 'lr':
            pts.append((E[0], S[1]))
        else:
            pts.append((S[0], E[1]))
        pts.append(E)
        # điểm `via` chỉ cần đúng một toạ độ: ép từng đoạn về vuông góc theo hướng ra khỏi nút
        fixed = [pts[0]]
        horiz = so in 'lr'
        for p in pts[1:-1]:
            q = fixed[-1]
            fixed.append((p[0], q[1]) if horiz else (q[0], p[1]))
            horiz = not horiz
        last = fixed[-1]
        if abs(last[0] - E[0]) > 0.5 and abs(last[1] - E[1]) > 0.5:  # còn lệch cả hai trục: thêm một khuỷu vào đúng mép nhận
            fixed.append((E[0], last[1]) if si in 'tb' else (last[0], E[1]))
        fixed.append(E)
        pts = [p for i, p in enumerate(fixed) if i == 0 or abs(p[0] - fixed[i - 1][0]) > 0.5 or abs(p[1] - fixed[i - 1][1]) > 0.5]
        color = EDGE.get(e.get('tone', 'ink'), INK)
        d = f'M{pts[0][0]:.1f},{pts[0][1]:.1f}'
        for i in range(1, len(pts)):
            p = pts[i]
            if i < len(pts) - 1:  # bo góc khuỷu
                q, nx = pts[i - 1], pts[i + 1]
                r = min(10, abs(p[0] - q[0]) / 2 + abs(p[1] - q[1]) / 2, abs(nx[0] - p[0]) / 2 + abs(nx[1] - p[1]) / 2)
                ux, uy = (p[0] - q[0], p[1] - q[1])
                ul = (ux * ux + uy * uy) ** .5 or 1
                vx, vy = (nx[0] - p[0], nx[1] - p[1])
                vl = (vx * vx + vy * vy) ** .5 or 1
                d += f' L{p[0] - ux / ul * r:.1f},{p[1] - uy / ul * r:.1f} Q{p[0]:.1f},{p[1]:.1f} {p[0] + vx / vl * r:.1f},{p[1] + vy / vl * r:.1f}'
            else:
                d += f' L{p[0]:.1f},{p[1]:.1f}'
        dash = ' stroke-dasharray="7 6"' if e.get('dash') else ''
        out.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="2.8"{dash} marker-end="url(#fc-{e.get("tone", "ink")})" stroke-linejoin="round" stroke-linecap="round"/>')
        xs += [p[0] for p in pts]
        ys += [p[1] for p in pts]
        if e.get('label'):
            if e.get('lpos'):
                lx, ly = cx(e['lpos'][0]), cy(e['lpos'][1])
            else:  # giữa đoạn dài nhất
                seg = max(range(len(pts) - 1), key=lambda i: abs(pts[i + 1][0] - pts[i][0]) + abs(pts[i + 1][1] - pts[i][1]))
                lx, ly = (pts[seg][0] + pts[seg + 1][0]) / 2, (pts[seg][1] + pts[seg + 1][1]) / 2
            labels.append((lx, ly, e['label'], color))

    # nút
    for n in spec['nodes']:
        w, h = size(n)
        x, y = cx(n['at'][0]) - w / 2, cy(n['at'][1]) - h / 2
        kind = n.get('kind', 'step')
        fill = TONES.get(n.get('tone'), PAPER)
        proj = n.get('mark') == 'project'
        stroke, sw = (BLUE, 3.6) if proj else (INK, 2.8)
        if kind == 'decision':
            mx, my = x + w / 2, y + h / 2
            poly = lambda dx, dy: f'{mx + dx:.1f},{y + dy:.1f} {x + w + dx:.1f},{my + dy:.1f} {mx + dx:.1f},{y + h + dy:.1f} {x + dx:.1f},{my + dy:.1f}'
            out.append(f'<polygon points="{poly(4, 4)}" fill="{INK}"/><polygon points="{poly(0, 0)}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}" stroke-linejoin="round"/>')
        else:
            rx = h / 2 if kind in ('start', 'end') else 9 if kind == 'lane' else 12
            out.append(f'<rect x="{x + 4:.1f}" y="{y + 4:.1f}" width="{w}" height="{h}" rx="{rx}" fill="{INK}"/>'
                       f'<rect x="{x:.1f}" y="{y:.1f}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')
        ts = n.get('tsize', 13.5 if kind in ('decision', 'lane') else 15)
        ss = 11.4
        inner = w * (0.62 if kind == 'decision' else 1) - 16
        tl = n['title'] if isinstance(n['title'], list) else wrap(n['title'], max(6, int(inner / (ts * 0.57))))
        sl = (n['sub'] if isinstance(n.get('sub'), list) else wrap(n['sub'], max(8, int(inner / (ss * 0.53))))) if n.get('sub') else []
        block = len(tl) * (ts + 2.5) + (len(sl) * (ss + 3) + 3 if sl else 0)
        ty = y + h / 2 - block / 2 + ts - 1
        fam = f' font-family="{MONO}"' if n.get('mono') else ''
        for i, t in enumerate(tl):
            out.append(f'<text x="{x + w / 2:.1f}" y="{ty + i * (ts + 2.5):.1f}" text-anchor="middle" font-size="{ts}" font-weight="800"{fam}>{esc(t)}</text>')
        sy = ty + (len(tl) - 1) * (ts + 2.5) + ss + 5
        for i, t in enumerate(sl):
            out.append(f'<text x="{x + w / 2:.1f}" y="{sy + i * (ss + 3):.1f}" text-anchor="middle" font-size="{ss}" font-weight="500">{esc(t)}</text>')
        if n.get('n') is not None:
            out.append(f'<circle cx="{x + 3:.1f}" cy="{y + 3:.1f}" r="10.5" fill="{SUN}" stroke="{INK}" stroke-width="2.4"/>'
                       f'<text x="{x + 3:.1f}" y="{y + 7:.1f}" text-anchor="middle" font-size="11" font-weight="800">{esc(n["n"])}</text>')
        if proj:
            out.append(f'<circle cx="{x + w - 3:.1f}" cy="{y + 3:.1f}" r="10" fill="{BLUE}" stroke="{INK}" stroke-width="2.2"/>'
                       f'<text x="{x + w - 3:.1f}" y="{y + 7.2:.1f}" text-anchor="middle" font-size="11.5" font-weight="800" fill="#fff">★</text>')
        xs += [x - 14, x + w + 14]
        ys += [y - 14, y + h + 8]

    # nhãn cạnh nằm trên cùng (không bị nút / cạnh khác che)
    for lx, ly, text, color in labels:
        lines = text if isinstance(text, list) else [text]
        wmax = max(len(t) for t in lines) * 6.1 + 14
        hh = len(lines) * 14 + 6
        out.append(f'<rect x="{lx - wmax / 2:.1f}" y="{ly - hh / 2:.1f}" width="{wmax:.1f}" height="{hh}" rx="7" fill="{PAPER}" stroke="{color}" stroke-width="1.8"/>')
        for i, t in enumerate(lines):
            out.append(f'<text x="{lx:.1f}" y="{ly - hh / 2 + 14.5 + i * 14:.1f}" text-anchor="middle" font-size="11" font-weight="700" fill="{color}">{esc(t)}</text>')
        xs += [lx - wmax / 2, lx + wmax / 2]
        ys += [ly - hh / 2, ly + hh / 2]

    x0, y0 = min(xs) - 8, min(ys) - 8
    vw, vh = max(xs) + 12 - x0, max(ys) + 14 - y0
    defs = ''.join(f'<marker id="fc-{k}" viewBox="0 0 10 10" refX="8.6" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>'
                   for k, c in EDGE.items())
    title = spec.get('title', 'Sơ đồ')
    return (f'<svg class="fc" viewBox="{x0:.0f} {y0:.0f} {vw:.0f} {vh:.0f}" role="img" aria-label="{esc(title)}" xmlns="http://www.w3.org/2000/svg" '
            f'font-family="Lexend, Noto Sans, system-ui, sans-serif" fill="{INK}"><title>{esc(title)}</title><defs>{defs}</defs>{"".join(out)}</svg>')


LEGEND = [('step', 'một bước'), ('decision', 'một lần rẽ'), ('start', 'đầu / cuối'), ('red', 'vòng quay lại'), ('blue', 'vòng sửa lỗi')]


def legend_html(project=False):
    """Chú giải hình khối dùng chung cho mọi sơ đồ (HTML, đặt dưới sơ đồ)."""
    items = [f'<span><svg width="30" height="18" viewBox="0 0 30 18"><rect x="2" y="2" width="26" height="14" rx="4" fill="{PAPER}" stroke="{INK}" stroke-width="2.4"/></svg>bước</span>',
             f'<span><svg width="26" height="20" viewBox="0 0 26 20"><polygon points="13,2 24,10 13,18 2,10" fill="{PAPER}" stroke="{INK}" stroke-width="2.4" stroke-linejoin="round"/></svg>chỗ rẽ</span>',
             f'<span><svg width="30" height="18" viewBox="0 0 30 18"><rect x="2" y="2" width="26" height="14" rx="7" fill="{PAPER}" stroke="{INK}" stroke-width="2.4"/></svg>đầu / cuối</span>',
             f'<span><svg width="30" height="12" viewBox="0 0 30 12"><path d="M2,6 L26,6" stroke="{RED}" stroke-width="2.8" stroke-dasharray="6 5"/></svg>quay lại vì góp ý</span>',
             f'<span><svg width="30" height="12" viewBox="0 0 30 12"><path d="M2,6 L26,6" stroke="{BLUE}" stroke-width="2.8" stroke-dasharray="6 5"/></svg>quay lại vì lỗi</span>']
    if project:
        items.append(f'<span><svg width="30" height="20" viewBox="0 0 30 20"><rect x="2" y="4" width="22" height="14" rx="4" fill="{PAPER}" stroke="{BLUE}" stroke-width="3"/><circle cx="24" cy="6" r="5.5" fill="{BLUE}" stroke="{INK}" stroke-width="1.6"/></svg>riêng của project này</span>')
    return f'<div class="fc-legend">{"".join(items)}</div>'


# ---------- bốn sơ đồ CHUNG (không nhắc project nào) ----------

CHARTS = {
    # 1. Vòng làm việc: hàng trên đi tới lúc giao, hàng dưới đi về lúc xong.
    'loop': {
        'title': 'Vòng làm việc: giao việc, làm rõ, tự làm, cho xem sớm, giao cho xem, kiểm nặng, hoàn tất',
        'node': [152, 74], 'gap': [40, 64],
        'nodes': [
            {'id': 'ask', 'at': [0, 0], 'kind': 'start', 'title': 'Giao việc', 'sub': 'chép nguyên văn', 'tone': 'sun'},
            {'id': 'clarify', 'at': [1, 0], 'title': 'Làm rõ', 'sub': 'hỏi tối đa 3 câu', 'tone': 'sky'},
            {'id': 'bench', 'at': [2, 0], 'title': 'Nhớ lại', 'sub': 'nạp bài học cũ', 'tone': 'green'},
            {'id': 'build', 'at': [3, 0], 'title': 'Tự làm', 'sub': 'viết, soát, chạy thật', 'tone': 'paper'},
            # Cho xem sớm (lib/show.py): người giao được nhìn thứ đang làm TRONG LÚC làm — quá hạn mà chưa cho xem thì máy chặn sửa code.
            {'id': 'peek', 'at': [4, 0], 'title': 'Cho xem sớm', 'sub': 'quá {show_min} phút: máy chặn', 'tone': 'sun'},
            {'id': 'ship', 'at': [5, 0], 'title': 'Giao cho xem', 'sub': 'bản thử + biên bản', 'tone': 'pink'},
            {'id': 'ok', 'at': [5, 1], 'kind': 'decision', 'title': 'Ưng chưa?', 'tone': 'white'},
            {'id': 'qc', 'at': [4, 1], 'title': 'Kiểm nặng', 'sub': 'các làn, context sạch', 'tone': 'lilac'},
            {'id': 'pass', 'at': [3, 1], 'kind': 'decision', 'title': 'Đạt hết?', 'tone': 'white'},
            {'id': 'fix', 'at': [4, 2], 'title': 'Sửa một lần', 'sub': 'gom đủ lỗi rồi sửa', 'tone': 'paper2'},
            {'id': 'done', 'at': [2, 1], 'kind': 'end', 'title': 'Hoàn tất', 'sub': 'dọn sạch đồ thử', 'tone': 'green'},
        ],
        'edges': [
            {'from': 'ask', 'to': 'clarify'}, {'from': 'clarify', 'to': 'bench'}, {'from': 'bench', 'to': 'build'}, {'from': 'build', 'to': 'peek'},
            {'from': 'peek', 'to': 'build', 'out': 't', 'in': 't', 'via': [[4, -0.62], [3, -0.62]], 'label': 'còn việc', 'tone': 'blue', 'dash': True, 'lpos': [3.5, -0.62]},
            {'from': 'peek', 'to': 'ship', 'label': 'xong'},
            {'from': 'ship', 'to': 'ok'},
            {'from': 'ok', 'to': 'qc', 'label': 'ưng'},
            {'from': 'ok', 'to': 'clarify', 'out': 'r', 'in': 't', 'via': [[5.66, 1], [5.66, -0.86], [1, -0.86]], 'label': 'góp ý → hỏi lại cho rõ', 'tone': 'red', 'dash': True, 'lpos': [2.2, -0.86]},
            {'from': 'qc', 'to': 'pass'},
            {'from': 'pass', 'to': 'done', 'label': 'đạt'},
            {'from': 'pass', 'to': 'fix', 'out': 'b', 'in': 'l', 'label': 'có lỗi', 'tone': 'blue', 'dash': True},
            {'from': 'fix', 'to': 'qc', 'out': 't', 'in': 'b', 'tone': 'blue', 'dash': True},
        ],
    },
    # 2. Trạng thái của việc: máy dựa vào đây để biết agent đã được nghỉ chưa.
    'states': {
        'title': 'Năm trạng thái của một việc và lúc agent được nghỉ',
        'node': [184, 72], 'gap': [62, 72],
        'nodes': [
            {'id': 'doing', 'at': [0, 0], 'title': 'ĐANG LÀM', 'sub': 'chưa được nghỉ', 'tone': 'sun'},
            {'id': 'review', 'at': [1, 0], 'title': 'CHỜ XEM', 'sub': 'đã giao · được nghỉ', 'tone': 'pink'},
            {'id': 'qc', 'at': [2, 0], 'title': 'ĐANG KIỂM NẶNG', 'sub': 'nghỉ khi kiểm chạy nền', 'tone': 'lilac'},
            {'id': 'done', 'at': [3, 0], 'kind': 'end', 'title': 'XONG', 'sub': 'đã dọn sạch', 'tone': 'green'},
            {'id': 'blocked', 'at': [0, 1], 'title': 'CHỜ CHỐT', 'sub': 'hỏi người giao · được nghỉ', 'tone': 'paper2'},
        ],
        'edges': [
            {'from': 'doing', 'to': 'review', 'label': 'giao'},
            {'from': 'review', 'to': 'qc', 'label': 'ưng'},
            {'from': 'qc', 'to': 'done', 'label': 'đạt hết'},
            # Người giao bấm "OK rồi" trên biên bản: đóng luôn, không kiểm nặng (.solid/book-server.py).
            {'from': 'review', 'to': 'done', 'out': 'b', 'in': 'b', 'via': [[1, 0.72], [3, 0.72]], 'label': 'bấm “OK rồi” · đóng luôn', 'tone': 'green', 'lpos': [2, 0.72]},
            {'from': 'review', 'to': 'doing', 'out': 't', 'in': 't', 'in_shift': 34, 'via': [[1, -0.72]], 'label': 'góp ý', 'tone': 'red', 'dash': True},
            {'from': 'qc', 'to': 'doing', 'out': 't', 'in': 't', 'in_shift': -34, 'via': [[2, -1.06]], 'label': 'có lỗi', 'tone': 'blue', 'dash': True},
            {'from': 'doing', 'to': 'blocked', 'out': 'b', 'in': 't', 'out_shift': -40, 'in_shift': -40, 'label': 'cần chốt'},
            {'from': 'blocked', 'to': 'doing', 'out': 't', 'in': 'b', 'out_shift': 40, 'in_shift': 40, 'label': 'đã chốt'},
        ],
    },
    # 3. Một sai lầm thành hai thứ: bài học để đọc, chốt để máy chặn.
    'memory': {
        'title': 'Một sai lầm thành bài học và chốt tự động; chốt soát mọi lệnh',
        'node': [152, 72], 'gap': [48, 60],
        'nodes': [
            {'id': 'wrong', 'at': [0, 0], 'kind': 'start', 'title': 'Làm sai', 'sub': 'hoặc bị sửa lưng', 'tone': 'red'},
            {'id': 'lesson', 'at': [1, 0], 'title': 'Bài học', 'sub': 'chữ, để đọc lại', 'tone': 'sky'},
            {'id': 'gate', 'at': [2, 0], 'title': 'Chốt tự động', 'sub': 'bài thử gắn vào máy', 'tone': 'sun'},
            {'id': 'cmd', 'at': [0, 1], 'kind': 'start', 'title': 'Lệnh sắp chạy', 'tone': 'paper'},
            {'id': 'hit', 'at': [1, 1], 'kind': 'decision', 'title': 'Trúng chốt?', 'tone': 'white'},
            {'id': 'run', 'at': [1, 2], 'kind': 'end', 'title': 'Cho chạy', 'tone': 'green'},
            {'id': 'stop', 'at': [2, 1], 'title': 'Chặn', 'sub': 'kèm lý do', 'tone': 'red'},
            {'id': 'right', 'at': [3, 1], 'kind': 'decision', 'title': 'Chặn đúng?', 'tone': 'white'},
            {'id': 'redo', 'at': [4, 1], 'kind': 'end', 'title': 'Làm cách đúng', 'tone': 'green'},
            {'id': 'mend', 'at': [3, 0], 'title': 'Sửa chốt', 'sub': 'thêm ca thử', 'tone': 'paper2'},
        ],
        'edges': [
            {'from': 'wrong', 'to': 'lesson'}, {'from': 'lesson', 'to': 'gate'},
            {'from': 'cmd', 'to': 'hit'},
            {'from': 'hit', 'to': 'run', 'label': 'không'},
            {'from': 'hit', 'to': 'stop', 'label': 'trúng'},
            {'from': 'gate', 'to': 'stop', 'out': 'b', 'in': 't', 'dash': True, 'label': 'gác'},
            {'from': 'stop', 'to': 'right'},
            {'from': 'right', 'to': 'redo', 'label': 'đúng'},
            {'from': 'right', 'to': 'mend', 'out': 't', 'in': 'b', 'label': 'nhầm', 'tone': 'blue', 'dash': True},
            {'from': 'mend', 'to': 'gate', 'tone': 'blue', 'dash': True},
        ],
    },
    # 4. Kiểm nặng: các làn của dự án chạy cùng lúc, mỗi làn một sub-agent context sạch; chờ đủ rồi mới sửa.
    'qc': {
        'title': 'Kiểm nặng: các làn chạy cùng lúc, mỗi làn một agent context sạch, chờ đủ rồi sửa một lần',
        'node': [158, 72], 'gap': [48, 12],
        'nodes': [
            {'id': 'ok', 'at': [0, 1.5], 'kind': 'start', 'title': 'Người giao ưng', 'tone': 'pink'},
            {'id': 'l1', 'at': [1, 0], 'kind': 'lane', 'title': 'Code', 'sub': 'đúng lời giao, không lách', 'tone': 'white', 'h': 60},
            {'id': 'l2', 'at': [1, 1], 'kind': 'lane', 'title': 'Dùng thật', 'sub': 'điều được giao, 3 cỡ màn', 'tone': 'white', 'h': 60},
            {'id': 'l3', 'at': [1, 2], 'kind': 'lane', 'title': 'Hồi quy', 'sub': 'chạy lại cả app', 'tone': 'white', 'h': 60},
            {'id': 'l4', 'at': [1, 3], 'kind': 'lane', 'title': 'Quy ước', 'sub': 'viết như code quanh nó', 'tone': 'white', 'h': 60},
            {'id': 'wait', 'at': [2, 1.5], 'title': 'Chờ đủ mọi làn', 'sub': 'đọc lại từng báo cáo', 'tone': 'sky'},
            {'id': 'bad', 'at': [3, 1.5], 'kind': 'decision', 'title': 'Có lỗi?', 'tone': 'white'},
            {'id': 'done', 'at': [4, 1.5], 'kind': 'end', 'title': 'Hoàn tất', 'sub': 'dọn sạch đồ thử', 'tone': 'green'},
            {'id': 'fix', 'at': [3, 4.25], 'title': 'Sửa một lần', 'sub': 'rồi tự kiểm lại', 'tone': 'paper2'},
        ],
        'edges': [
            {'from': 'ok', 'to': 'l1', 'out': 'r', 'in': 'l'}, {'from': 'ok', 'to': 'l2', 'out': 'r', 'in': 'l'},
            {'from': 'ok', 'to': 'l3', 'out': 'r', 'in': 'l'}, {'from': 'ok', 'to': 'l4', 'out': 'r', 'in': 'l'},
            {'from': 'l1', 'to': 'wait', 'out': 'r', 'in': 'l'}, {'from': 'l2', 'to': 'wait', 'out': 'r', 'in': 'l'},
            {'from': 'l3', 'to': 'wait', 'out': 'r', 'in': 'l'}, {'from': 'l4', 'to': 'wait', 'out': 'r', 'in': 'l'},
            {'from': 'wait', 'to': 'bad'},
            {'from': 'bad', 'to': 'done', 'label': 'không'},
            {'from': 'bad', 'to': 'fix', 'label': 'có', 'tone': 'blue', 'dash': True},
            {'from': 'fix', 'to': 'ok', 'out': 'l', 'in': 'b', 'label': 'kiểm lại mọi làn', 'tone': 'blue', 'dash': True},
        ],
        'bands': [{'label': 'context sạch', 'box': [1, 0, 1, 3], 'tone': 'lilac'}],
    },
}


def load_patch(path):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return {}


def chart(name, patch=None, facts=None):
    """SVG của sơ đồ `name`: bản chung, hoặc bản chung + vá của project."""
    # Sơ đồ chung không có số của project nào: hạn cho xem sớm lấy mặc định của engine; project đưa số của mình qua `facts`.
    from . import pool
    return render(patched(CHARTS[name], (patch or {}).get(name)), {'show_min': pool.DEFAULT_CONFIG['show']['every_min'], **(facts or {})})
