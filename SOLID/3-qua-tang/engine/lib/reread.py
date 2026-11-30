"""SOLID · reread: sau auto-compact, agent BẮT BUỘC đọc lại đủ sự thật của phiên trước mọi hành động khác.

Vì sao có (user 2026-11-21, "critical gấp 20 lần lỗi production"): sau compact agent tin bản tóm tắt do chính nó viết ("0.20.5 đã release" — sai,
0.20.5 chưa push), không mở lại lời user nguyên văn (user đã chốt "0.20.5 là version cuối cùng" từ 19/11) nên tự bịa ra 0.20.6 rồi hỏi lại user
hai lần chuyện đã chốt. Workbench in lúc compact còn cắt bớt — cắt mất đúng những yêu cầu MỚI NHẤT.

Cách gác: hook SessionStart(compact) đặt cờ `reread_due` trong session.json. Khi cờ còn, hook PreToolUse từ chối MỌI công cụ trừ `solid reread`,
hook Stop từ chối dừng. `solid reread` in lần lượt từng phần (mỗi phần vừa một lần đọc output) — KHÔNG cắt chữ:
  1. trạng thái phát hành đọc thẳng từ git (bản ở ref đã phát hành, bản ở máy, commit chưa push, từng worktree: nhánh, version, thay đổi chưa commit)
  2. GOAL: tên, trạng thái, lần ship gần nhất, danh sách yêu cầu
  3. toàn bộ lời user nguyên văn của phiên, MỚI NHẤT TRƯỚC
  4. toàn bộ nhật ký phiên, mới nhất trước
  5. kiến thức + sai lầm đã nạp (recall.md), sổ rác đang mở
In xong phần cuối thì cờ mới được gỡ. Bản tóm tắt compact không phải nguồn sự thật cho thứ máy kiểm được.
"""
import json
import subprocess
from pathlib import Path

from . import pool

PART = 18000  # ký tự mỗi phần: vừa một lần đọc output của Bash, không bị cắt


def git(repo, *args):
    r = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True, timeout=30)
    return r.stdout.strip() if r.returncode == 0 else None


def version_at(repo, ref, file):
    raw = git(repo, 'show', f'{ref}:{file}')
    try:
        return json.loads(raw).get('version') if raw else None
    except ValueError:
        return None


def release_state():
    cfg = pool.config().get('release')
    if not cfg:
        return ['(project chưa khai `release` trong config.json — không đọc được trạng thái phát hành)']
    repo = pool.ROOT / cfg['repo']
    ref, file = cfg['ref'], cfg['file']
    out = [f"Bản ĐÃ PHÁT HÀNH (ref `{ref}` của `{cfg['repo']}`): {version_at(repo, ref, file) or '?'} — commit {git(repo, 'log', '-1', '--format=%h %s', ref) or '?'}"]
    fetch = repo / '.git' / 'FETCH_HEAD'
    if fetch.exists():
        import time
        out.append(f"  (ref cập nhật lần cuối lúc fetch {time.strftime('%Y-%m-%d %H:%M', time.localtime(fetch.stat().st_mtime))}; fetch lỗi thì ref có thể cũ — đối chiếu lời user)")
    wt = git(repo, 'worktree', 'list', '--porcelain') or ''
    trees = []
    cur = {}
    for line in wt.splitlines() + ['']:
        if not line:
            if cur:
                trees.append(cur)
            cur = {}
        elif line.startswith('worktree '):
            cur['path'] = line[9:]
        elif line.startswith('branch '):
            cur['branch'] = line[7:].replace('refs/heads/', '')
    for t in trees:
        p = t['path']
        ver = None
        try:
            ver = json.loads((Path(p) / file).read_text()).get('version')
        except (OSError, ValueError):
            pass
        ahead = git(p, 'log', '--oneline', f'{ref}..HEAD') or ''
        dirty = git(p, 'status', '--short') or ''
        out.append(f"Worktree {p} · nhánh {t.get('branch', '(detached)')} · version ở máy {ver or '?'} · {len(ahead.splitlines())} commit CHƯA PHÁT HÀNH · {len(dirty.splitlines())} file chưa commit")
        for l in ahead.splitlines()[:25]:
            out.append(f'    chưa phát hành: {l}')
        for l in dirty.splitlines()[:15]:
            out.append(f'    chưa commit: {l}')
    return out


def build(sess):
    goal = sess.goal or {}
    sec = ['=== SOLID reread: ĐỌC HẾT trước khi làm gì khác. Bản tóm tắt compact KHÔNG phải nguồn sự thật cho thứ máy kiểm được. ===',
           '## 1. Trạng thái phát hành (đọc thẳng từ git)', *release_state(), '',
           f"## 2. GOAL [{goal.get('status')}] {goal.get('title')}"]
    if goal.get('ship'):
        sh = goal['ship']
        sec += [f"Lần ship gần nhất {sh.get('at')} · biên bản {sh.get('report')} · bản dev: {sh.get('dev')}", 'Báo cáo đã gửi user:', sh.get('summary', '')]
    for u in goal.get('requests', []):
        sec.append(f"{u['id']}: {u['text'][:240]}")
    prompts = []
    p = sess.dir / 'prompts.jsonl'
    if p.exists():
        for line in p.read_text().splitlines():
            try:
                x = json.loads(line)
            except ValueError:
                continue
            # Thông báo việc nền / monitor do harness chèn vào lượt user không phải lời user: bỏ, để lời thật không bị chìm.
            if (x.get('prompt') or '').lstrip().startswith('<task-notification>') or not (x.get('prompt') or '').strip():
                continue
            prompts.append(x)
    sec += ['', f'## 3. Lời user nguyên văn — {len(prompts)} lời, MỚI NHẤT TRƯỚC (đây là chân lý; điều user đã chốt thì làm theo, không hỏi lại)']
    for i, x in enumerate(reversed(prompts)):
        sec.append(f"[{len(prompts) - i}] {x.get('at')}: {x.get('prompt')}")
    log = sess.tail_log(10 ** 6)
    sec += ['', f'## 4. Nhật ký phiên — {len(log)} mốc, mới nhất trước', *reversed(log)]
    recall = sess.dir / 'recall.md'
    sec += ['', '## 5. Kiến thức + sai lầm đã nạp', recall.read_text() if recall.exists() else '(chưa recall)']
    trash = sess.open_trash()
    sec += ['', '## 6. Sổ rác đang mở (bản test / bản dev / máy ảo còn chạy)'] + ([f"#{t['id']} {t['what']}" for t in trash] or ['(trống)'])
    text = '\n'.join(sec)
    return [text[i:i + PART] for i in range(0, len(text), PART)] or ['']


def due(sess):
    return bool(sess.meta.get('reread_due'))


def arm(sess):
    sess.set_meta(reread_due=pool.now(), reread_next=0)


def next_part(sess):
    """In phần kế; in xong phần cuối thì gỡ cờ. Dựng lại nội dung mỗi lần (sổ có thể vừa đổi) nhưng đi tiếp theo số thứ tự đã in."""
    parts = build(sess)
    i = min(sess.meta.get('reread_next', 0), len(parts) - 1)
    last = i == len(parts) - 1
    out = f'--- PHẦN {i + 1}/{len(parts)} ---\n{parts[i]}'
    if last:
        sess.set_meta(reread_due=None, reread_next=0)
        sess.event('reread', parts=len(parts))
        out += '\n--- HẾT. Đã đọc đủ: giờ mới được làm tiếp. Điều nào trong bản tóm tắt compact ngược với các phần trên thì phần trên đúng. ---'
    else:
        sess.set_meta(reread_next=i + 1)
        out += f'\n--- CÒN {len(parts) - i - 1} PHẦN: chạy lại `solid reread` để đọc tiếp. Mọi công cụ khác vẫn bị chặn tới phần cuối. ---'
    return out
