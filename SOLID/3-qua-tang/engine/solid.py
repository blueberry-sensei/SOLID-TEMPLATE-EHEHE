#!/usr/bin/env python3
"""SOLID — workflow "ship nhanh để user nghiệm thu, review và QC khi cần release".

  solid brief                              in workbench của phiên (agent không có hook tự chạy lệnh này)
  solid reread                             sau auto-compact: đọc lại đủ sự thật của phiên, từng phần (hook chặn mọi việc khác tới phần cuối)
  solid goal set "<tên>" --request "<nguyên văn>" [--clarified "…"]
  solid recall "<mô tả việc>" ["<module / triệu chứng>" …]
  solid know add --title … --event … [--tag …]          ghi kiến thức (tự so trùng → gộp)
  solid mistake add --title … --rule … --gate f.json     ghi sai lầm: văn bản + cổng chặn trong hook
  solid gate test                                         mọi cổng phải tự chứng minh chặn được
  solid show "<user dùng thử được gì>" --media <ảnh> [--req U…] [--dev-port N | --no-dev "…"]
                                                          cho user XEM SỚM lúc còn đang làm (quá hạn mà chưa cho xem: hook chặn sửa code)
  solid goal ship --summary-file f --report <slug> --checked "…"
  solid goal feedback "<nguyên văn>" | approve | qc-fail "…" | complete | block "…" | resume
  solid qc record <làn> PASS|FAIL --evidence … | qc status
  solid trash add "<thứ sẽ phải dọn>" [--keep complete] | trash done <id> | trash list
  solid effect --doing "…" --happened "…" --result "…" [--ref ID] | gate oan <ID> (cùng 3 câu) | events show
                                                          sổ sự kiện của phiên → thẻ "flow đã làm gì" đầu mỗi biên bản
  solid report new <slug> … | report build [<slug>]      biên bản nghiệm thu + sổ ở <root>/index.html
  solid blueprint [<thư mục>]                             dựng bài thiết kế (HTML + PDF) để mang sang dự án khác
  solid init <thư mục project khác>                       cài lại đúng bộ engine này vào project khác
"""
import argparse
import json
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import brain, checks, effect, gates, hooks, pool, reread, show  # noqa: E402
from lib.pool import Session  # noqa: E402


def need_session(args, create=True):
    sess = Session.find(getattr(args, 'session', None), create=create, meta={'source': 'cli', 'cwd': os.getcwd()})
    if not sess:
        raise SystemExit('Không biết phiên nào: đặt SOLID_SESSION=<id tuỳ ý> (Claude Code tự có CLAUDE_CODE_SESSION_ID).')
    return sess


def note(args, kind, **data):
    """Ghi một sự kiện vào sổ của phiên đang chạy (lib/effect.py); lệnh chạy ngoài phiên thì thôi."""
    sess = Session.find(getattr(args, 'session', None))
    if sess:
        sess.event(kind, **data)


def read_text_arg(value, file):
    if file:
        return Path(file).read_text().strip()
    return (value or '').strip()


# ---------- goal ----------

def goal_set(args):
    sess = need_session(args)
    goal = sess.goal
    reqs = list(args.request or []) + [Path(f).read_text().strip() for f in (args.request_file or [])]
    if goal and goal['status'] != 'COMPLETED':
        if not args.add:
            raise SystemExit(checks.say('goal.one', f"Phiên đang có GOAL [{goal['status']}] {goal['title']}. Thêm yêu cầu vào goal đó: --add; goal khác hẳn thì hoàn tất goal cũ trước."))
        if goal['status'] != 'IN_PROCESS':
            raise SystemExit(checks.say('goal.feedback', f"GOAL đang {goal['status']}: lời mới của user đi qua `goal feedback`."))
    else:
        off = stale_reports()
        if off:  # sổ đang nói sai về việc cũ (bản đã phát hành mà còn ghi "chờ nghiệm thu"…): đưa sổ về đúng thực tế rồi mới mở việc mới
            raise SystemExit(checks.say('goal.stale_reports', 'Sổ biên bản đang lệch thực tế — `solid report sync` trước khi mở việc mới:\n- ' + '\n- '.join(off)))
        if goal:  # goal cũ đã COMPLETED → cất đi, mở goal mới trong cùng phiên
            n = len(list(sess.dir.glob('goal-*.json'))) + 1
            (sess.dir / 'goal.json').rename(sess.dir / f'goal-{n}.json')
            for f in ('recall.md', 'qc.json'):
                if (sess.dir / f).exists():
                    (sess.dir / f).rename(sess.dir / f'{Path(f).stem}-{n}{Path(f).suffix}')
        if not args.title or not reqs:
            raise SystemExit(checks.say('goal.verbatim', 'Cần tên goal và ít nhất một --request (lời user NGUYÊN VĂN, không diễn giải).'))
        goal = {'title': args.title, 'status': None, 'created': pool.now(), 'requests': [], 'clarified': [], 'feedback': [], 'history': [], 'needs_recall': True}
        sess.save_goal(goal)
        goal = sess.move('IN_PROCESS', 'mở goal')
    for r in reqs:
        goal['requests'].append({'id': f"U{len(goal['requests']) + 1}", 'text': r, 'at': pool.now()})
    goal['clarified'] += args.clarified or []
    if reqs:
        goal['needs_recall'] = True
    sess.save_goal(goal)
    print(f"GOAL [{goal['status']}] {goal['title']} — {len(goal['requests'])} yêu cầu. Bước kế: `solid recall …` rồi mới sửa code.")


def goal_show(args):
    sess = need_session(args, create=False)
    print(hooks.brief(sess) if sess else 'Phiên chưa có workbench.')


def cmd_reread(args):
    sess = need_session(args, create=False)
    if not sess:
        raise SystemExit('Phiên chưa có workbench.')
    print(reread.next_part(sess))


def report_built(slug):
    d = pool.POOL / 'reports' / slug
    src, out = d / 'report.json', d / 'index.html'
    return src.exists() and out.exists() and out.stat().st_mtime >= src.stat().st_mtime


def goal_reports(goal):
    """Biên bản của việc này: chốt ở lần giao đầu tiên, mọi vòng góp ý sau sửa tiếp chính chúng."""
    if not goal:
        return []
    return goal.get('reports') or [x.strip() for x in str((goal.get('ship') or {}).get('report') or '').split(',') if x.strip()]


def goal_ship(args):
    sess = need_session(args)
    goal = sess.goal
    if not goal:
        raise SystemExit('Chưa có GOAL.')
    summary = read_text_arg(args.summary, args.summary_file)
    problems = []
    if not summary:
        problems.append(checks.say('ship.summary', 'thiếu báo cáo ngắn (--summary / --summary-file): viết cho người KHÔNG theo dõi tiến trình cũng hiểu ngay'))
    limit = pool.config().get('summary_max', 1500)  # project chỉnh được: user đọc lướt thì để thấp
    if len(summary) > limit:
        problems.append(checks.say('ship.summary_len', f'báo cáo ngắn đang dài {len(summary)} ký tự (tối đa {limit})'))
    if not args.checked:
        problems.append(checks.say('ship.checked', 'thiếu --checked: liệt kê điều đã TỰ kiểm (chạy thật, có ảnh/số đo), mỗi điều một --checked'))
    from lib import report
    # Ship = giao thứ ĐÃ XONG. Điều chưa kiểm được / cần user quyết thì hỏi thẳng trong phiên TRƯỚC khi ship (`solid goal block "<câu hỏi>"`),
    # chốt xong mới làm tiếp; không gửi kèm một danh sách "còn mở" (user 2026-11-14: "nó không gọi là xong, nó là đối phó").
    if args.unverified:
        problems.append(checks.say('ship.unverified', '--unverified đã bỏ: việc chưa kiểm được hoặc cần user quyết thì `solid goal block "<câu hỏi>"` để chốt ngay trong phiên, xong mới ship'))
    m = report.OPEN_RE.search(summary or '')
    if m:
        problems.append(checks.say('ship.open', f'báo cáo ngắn còn việc mở ("{m.group(0)}") — làm cho xong hoặc `solid goal block` để hỏi, không ship kèm việc dở'))
    # Mỗi việc để lại ít nhất một kiến thức cho phiên sau (kiến trúc, lệnh chạy, số đo, điều user chốt), không thì phiên sau dò lại từ đầu.
    learned = [e for e in sess.events() if e['kind'] in ('know_add', 'fuse') and e['at'] >= goal.get('created', '')]
    if not learned and not args.no_knowledge:
        problems.append(checks.say('ship.knowledge', 'việc này chưa để lại kiến thức nào cho phiên sau: `solid know add --title … --event "…"` (kiến trúc, lệnh chạy, '
                                   'số đo, điều user chốt; mỗi --event một câu trọn nghĩa), hoặc `--no-knowledge "vì sao việc này không có kiến thức mới"`'))
    # User góp ý = agent đã làm sai hoặc thiếu hiểu biết: lần giao sau phải mang theo bài học, không thì lần sau lại sai y vậy.
    last_feedback = (goal.get('feedback') or [{}])[-1]
    since = sess.events()[last_feedback['events_seen']:] if 'events_seen' in last_feedback else [e for e in sess.events() if e['at'] >= last_feedback.get('at', '')]
    if last_feedback.get('at') and not args.no_lesson and not [e for e in since if e['kind'] in ('mistake_add', 'know_add', 'fuse')]:
        problems.append(checks.say('ship.lesson', 'user đã góp ý mà phiên chưa ghi bài học nào từ lúc đó: `solid mistake add …` (làm sai, bị sửa lưng; kèm cổng) '
                                   'hoặc `solid know add …` (điều user chốt, kiến thức mới), hoặc `--no-lesson "vì sao góp ý này không có bài học"`'))
    had = goal_reports(goal)
    if had and sorted(x.strip() for x in args.report.split(',')) != sorted(had):
        problems.append(checks.say('ship.one_report', f"việc này đã giao biên bản {', '.join(had)}: sửa tiếp đúng biên bản đó (cập nhật nội dung theo góp ý rồi `solid report build`), không giao biên bản khác"))
    for slug in args.report.split(','):
        if (pool.POOL / 'reports' / slug / 'report.json').exists():
            problems += [checks.say('ship.report_rules', f'biên bản `{slug}`: {e}') for e in report.lint(report.load(slug))[0]]
    for slug in args.report.split(','):  # một lần ship có thể kèm nhiều biên bản (vd workflow + bản phát hành)
        if not report_built(slug):
            problems.append(checks.say('ship.report_built', f'biên bản nghiệm thu `{slug}` chưa build hoặc cũ hơn report.json → `solid report build {slug}`'))
    for m in args.media or []:
        if not Path(m).is_absolute() or not Path(m).exists():
            problems.append(checks.say('ship.media', f'media phải là đường dẫn tuyệt đối có thật: {m}'))
    n, errs = gates.selftest()
    errs += checks.selftest() + show.selftest()
    if errs:
        problems.append(checks.say('ship.gates_green', f'chốt đang đỏ ({len(errs)}): `solid gate test`'))
    off = stale_reports(skip=[x.strip() for x in str(args.report).split(',')])  # biên bản đang giao sẽ đổi trạng thái ngay sau lệnh này
    if off:
        problems.append(checks.say('ship.stale_reports', 'sổ biên bản đang lệch thực tế (`solid report sync`): ' + '; '.join(off)))
    trash = sess.open_trash('review')
    if trash:
        problems.append(checks.say('ship.trash', 'còn rác test chưa dọn: ' + '; '.join(f"#{t['id']} {t['what']}" for t in trash)))
    if problems:
        raise SystemExit('Chưa ship được:\n- ' + '\n- '.join(problems))
    for slug in args.report.split(','):  # biên bản nhớ phiên nào đã làm ra nó: thẻ "flow đã làm gì" đọc sổ sự kiện của các phiên này
        src = pool.POOL / 'reports' / slug / 'report.json'
        rep = json.loads(src.read_text())
        if sess.id not in rep.setdefault('sessions', []):
            rep['sessions'].append(sess.id)
            pool.write_json(src, rep)
    report.build(strict=args.report.split(','))
    goal['reports'] = had or [x.strip() for x in args.report.split(',')]
    goal['ship'] = {'at': pool.now(), 'summary': summary, 'report': args.report, 'no_lesson': args.no_lesson or '', 'no_knowledge': args.no_knowledge or '', 'media': args.media or [], 'dev': args.dev or '', 'checked': args.checked,
                    'unverified': args.unverified or []}
    sess.save_goal(goal)
    sess.move('USER_REVIEWING', f'ship kèm biên bản {args.report}')
    index = pool.ROOT / 'index.html'
    print('ĐÃ SHIP → USER_REVIEWING. Gửi user đúng các thứ sau, ngắn gọn:')
    print(f'1. Báo cáo ngắn:\n{summary}')
    print(f'2. Biên bản nghiệm thu: {index} → mục `{args.report}`')
    if args.dev:
        print(f'3. Bản dev dùng thử: {args.dev}')
    for m in args.media or []:
        print(f'   {m}')
    for u in args.unverified or []:
        print(f'   chưa kiểm chứng: {u}')


def cmd_show(args):
    """Cho xem sớm (lib/show.py): ghi một lần user được nhìn thứ đang làm. Không đổi trạng thái GOAL, không cần biên bản."""
    sess = need_session(args)
    goal = sess.goal
    if not goal or goal['status'] != 'IN_PROCESS':
        raise SystemExit(f"Cho xem sớm chỉ dùng lúc GOAL đang IN_PROCESS (đang {goal['status'] if goal else 'chưa có GOAL'}).")
    cfg, problems = show.settings(), []
    text = (args.text or '').strip()
    if len(text) < 12 or len(text) > 400:
        problems.append(checks.say('show.plain', 'cần một câu lời thường (12–400 ký tự): user dùng thử được gì, ở đâu'))
    media = args.media or []
    bad = [m for m in media if not (os.path.isabs(m) and os.path.isfile(m) and os.path.getsize(m) > 0)]
    if not media or bad:
        problems.append(checks.say('show.media', 'cần ít nhất một --media là file có thật, đường dẫn tuyệt đối' + (f" (không thấy: {', '.join(bad)})" if bad else '')))
    known = {u['id'] for u in goal.get('requests', [])}
    unknown = [r for r in (args.req or []) if r not in known]
    if unknown:
        problems.append(checks.say('show.req', f"yêu cầu lạ: {', '.join(unknown)} (GOAL có: {', '.join(sorted(known))})"))
    if cfg['need_dev'] and not args.no_dev:
        if not args.dev_port:
            problems.append(checks.say('show.dev', 'project này có app chạy được: mở bản chạy thử rồi đưa --dev-port <cổng>, hoặc --no-dev "vì sao chưa có bản chạy được"'))
        elif not show.listening(args.dev_port):
            problems.append(checks.say('show.dev', f'không có gì đang nghe ở cổng {args.dev_port}: bản chạy thử chưa mở'))
    if problems:
        raise SystemExit('Chưa ghi được lần cho xem:\n- ' + '\n- '.join(problems))
    minutes, why, since = show.worked_min(goal)
    entry = {'at': pool.now(), 'text': text, 'reqs': args.req or [], 'media': media, 'after_min': minutes}
    if args.dev_port and not args.no_dev:
        entry['dev_port'] = int(args.dev_port)
    if args.no_dev:
        entry['no_dev'] = args.no_dev
    goal.setdefault('shows', []).append(entry)
    sess.save_goal(goal)
    sess.event('show', **{k: v for k, v in entry.items() if k != 'at'})
    sess.log(f"CHO XEM SỚM ({', '.join(entry['reqs']) or 'chung'}): {text}")
    print(f"Đã ghi lần cho xem thứ {len(goal['shows'])} (sau {show.human(minutes)} làm việc). NÓI VỚI USER NGAY trong lượt này, đúng câu này kèm đường dẫn:")
    print(f'  {text}')
    for m in media:
        print(f'  {m}')
    if entry.get('dev_port'):
        print(f"  bản chạy thử đang mở ở cổng {entry['dev_port']}")


def goal_feedback(args):
    sess = need_session(args)
    # User nói thêm lúc agent đang làm dở (IN_PROCESS) cũng là feedback: ghi nguyên văn, không cần đổi trạng thái.
    goal = sess.goal if (sess.goal or {}).get('status') == 'IN_PROCESS' else sess.move('IN_PROCESS', 'user feedback')
    text = read_text_arg(args.text, args.file)
    goal['approved'] = False
    # events_seen: bài học phải ghi SAU lời góp ý này (so theo thứ tự sự kiện; đồng hồ chỉ tới phút nên so giờ thì bài ghi ngay trước cũng lọt).
    goal['feedback'].append({'at': pool.now(), 'text': text, 'events_seen': len(sess.events())})
    goal['requests'].append({'id': f"U{len(goal['requests']) + 1}", 'text': text, 'at': pool.now()})
    goal['needs_recall'] = True
    sess.save_goal(goal)
    print('GOAL → IN_PROCESS. Quay lại bước đầu: làm rõ điều chưa rõ trong feedback, `solid recall …`, rồi mới sửa.')


def goal_approve(args):
    sess = need_session(args)
    goal = sess.goal
    if args.requeue:  # sau qc-fail: đã sửa một thể + tự kiểm lại → QC lại, không bắt user duyệt lần hai
        if not goal or goal['status'] != 'IN_PROCESS' or not goal.get('approved'):
            raise SystemExit('--requeue chỉ dùng sau `goal qc-fail` của một GOAL user đã ưng.')
        goal['status'] = 'USER_REVIEWING'
        sess.save_goal(goal)
    goal = sess.move('QC_VALIDATION', 'QC lại sau khi sửa' if args.requeue else 'user ưng ý')
    goal['approved'] = True
    sess.save_goal(goal)
    sess.save_qc({'round': sess.qc.get('round', 0) + 1, 'lanes': {}})
    lanes = ', '.join(pool.config()['qc_lanes'])
    print(f'GOAL → QC_VALIDATION. Chạy SONG SONG các làn [{lanes}] trong hộp kín, chờ đủ rồi mới sửa một thể.')


def goal_qc_fail(args):
    sess = need_session(args)
    goal = sess.move('IN_PROCESS', f'QC fail: {args.text}')
    goal['needs_recall'] = True
    sess.save_goal(goal)
    print('GOAL → IN_PROCESS. Sửa hết issue một thể, tự kiểm lại happy case + case xung quanh, rồi `solid goal approve --requeue`.')


def goal_complete(args):
    sess = need_session(args)
    goal = sess.goal
    problems = []
    if goal['status'] == 'QC_VALIDATION':
        lanes, qc = pool.config()['qc_lanes'], sess.qc.get('lanes', {})
        bad = [ln for ln in lanes if qc.get(ln, {}).get('verdict') != 'PASS']
        if bad:
            problems.append(checks.say('complete.qc', f"QC chưa PASS đủ: {', '.join(bad)}"))
    elif goal['status'] == 'USER_REVIEWING':
        if not args.no_qc:
            problems.append(checks.say('complete.no_qc', 'GOAL chưa qua QC. Việc không phát hành sản phẩm (tài liệu, công cụ nội bộ) và user đã ưng: --no-qc "lý do".'))
    report = (goal.get('ship') or {}).get('report')
    if not report or not all(report_built(slug) for slug in report.split(',')):
        problems.append(checks.say('complete.report', 'biên bản nghiệm thu bản cuối chưa build'))
    trash = sess.open_trash()
    if trash:
        problems.append(checks.say('complete.trash', 'còn rác chưa dọn: ' + '; '.join(f"#{t['id']} {t['what']}" for t in trash)))
    if problems:
        raise SystemExit('Chưa hoàn tất được:\n- ' + '\n- '.join(problems))
    sess.move('COMPLETED', args.no_qc and f'không QC: {args.no_qc}' or 'QC PASS đủ làn')
    print(f"GOAL → COMPLETED. Gửi lại user biên bản nghiệm thu bản cuối: {pool.ROOT / 'index.html'} → `{report}`.")


def goal_block(args):
    need_session(args).move('BLOCKED', args.text)
    print('GOAL → BLOCKED. Nói rõ với user đúng một điều cần họ quyết.')


def goal_resume(args):
    sess = need_session(args)
    sess.move('IN_PROCESS', 'tiếp tục')
    print('GOAL → IN_PROCESS.')


# ---------- recall / knowledge / mistakes ----------

def fmt_entry(e, score=None, top=None):
    head = f"- {e.id}" + (f" ({score:.2f})" if score is not None else '') + f" {e.title}"
    if e.kind == 'M':
        gate = e.fields.get('Cổng', '')
        return head + f"\n  Luật: {e.fields.get('Luật', '')}" + (f"\n  Cổng: {gate}" if gate else '')
    body = top or e.events[:4] or [f"{k}: {v}" for k, v in list(e.fields.items())[:4] if k != 'Trạng thái']
    return head + ''.join(f"\n  · {x[:420]}" for x in body) + (f"\n  (còn {len(e.events) - len(body)} sự kiện: {e.path})" if len(e.events) > len(body) else '')


def cmd_recall(args):
    sess = need_session(args)
    cfg = pool.config()
    seen, blocks, offline = set(), [], None
    for q in args.query:
        part = []
        for kind in ('M', 'K'):
            res, off = brain.search(q, kind=kind, k=args.k)
            offline = offline or off
            for r in res:
                if r['id'] in seen or (not off and r['score'] < 0.50):
                    continue
                seen.add(r['id'])
                part.append(fmt_entry(brain.load(r['id']), r['score'], r['top']))
        blocks.append(f'### Truy vấn: {q}\n' + ('\n'.join(part) if part else '(không có tri thức khớp — vùng này chưa có ghi chép, đọc thẳng source)'))
    text = '\n\n'.join(blocks) + '\n'
    path = sess.dir / 'recall.md'
    old = path.read_text() if (path.exists() and args.append) else ''
    path.write_text(old + text)
    goal = sess.goal
    if goal:
        goal['needs_recall'] = False
        sess.save_goal(goal)
    sess.event('recall', queries=args.query, ids=sorted(seen), offline=bool(offline))
    if offline:
        print(f'CẢNH BÁO: {offline} → recall theo TỪ KHOÁ, có thể sót tri thức liên quan gián tiếp.')
    print(text)
    print(f'({len(seen)} entry, đã lưu {path}; mở file entry ra đọc đủ trước khi tin.)')


def cmd_search(args):
    res, offline = brain.search(args.query, kind=args.kind, k=args.k, include_inactive=args.all)
    if offline:
        print(f'CẢNH BÁO: {offline} → chỉ khớp từ khoá.')
    for r in res:
        print(f"{r['id']} {r['score']:.2f} [{r['status']}] {r['title']}\n    ↳ {r['hit'][:200]}\n    {r['path']}")


def write_entry(args, kind, fields, gate_file=None):
    """Đường ghi chung của kiến thức và sai lầm: xếp hạng lại với kho → trùng thì gộp (fusion), không thì ghi mới."""
    cfg = pool.config()['similarity']
    with pool.locked(pool.POOL / KLOCK):
        new = brain.Entry(brain.next_id(kind), pool.today(), args.title, ['#' + t.lstrip('#') for t in (args.tag or [])],
                          {'Trạng thái': 'ACTIVE', **{k: v for k, v in fields.items() if v}}, list(args.event or []))
        if not new.events:
            raise SystemExit(checks.say('learn.event', 'Cần ít nhất một --event: mỗi sự kiện là một mệnh đề trọn nghĩa, định danh để trong `backtick`.'))
        if args.fuse:
            return fuse(args, new, gate_file)
        sims, offline = brain.similar(new)
        if offline:
            print(f'CẢNH BÁO: {offline} → không so trùng được bằng embedding; tự `solid search` trước khi ghi.')
        top = sims[0] if sims else (0, None)
        if top[0] >= cfg['fuse'] and not args.distinct:
            other = brain.load(top[1])
            note(args, 'dedupe_stop', title=args.title, similar=other.id, score=round(top[0], 2))
            raise SystemExit(checks.say('learn.duplicate', f"TRÙNG với {other.id} (độ giống {top[0]:.2f}): {other.title}\n  {other.path}\n"
                                        f"→ gộp: thêm --fuse {other.id}   |   thật sự khác: thêm --distinct \"khác ở chỗ nào\""))
        if args.distinct and top[1]:
            new.fields['Khác với'] = f'{top[1]}: {args.distinct}'
        if kind == 'M':
            new.fields['Cổng'] = install_gate(new.id, gate_file, args.title) if gate_file else f'không gắn cổng được: {args.no_gate}'
        path = brain.save(new)
        brain.reindex(quiet=True)
        note(args, 'mistake_add' if kind == 'M' else 'know_add', id=new.id, title=new.title, gate=bool(gate_file))
        print(f'Đã ghi {new.id}: {path}')
        for score, other in sims:
            if score >= cfg['related']:
                print(f'  liên quan: {other} ({score:.2f})')
        return new


def fuse(args, new, gate_file):
    old = brain.load(args.fuse)
    if old.kind != new.kind:
        raise SystemExit(checks.say('learn.same_kind', 'Chỉ gộp entry cùng loại.'))
    have = {e.strip().lower() for e in old.events}
    added = [e for e in new.events if e.strip().lower() not in have]
    old.events += added
    old.fields['Lần gặp'] = str(int(old.fields.get('Lần gặp', '1')) + 1)
    old.fields['Gặp lại'] = (old.fields.get('Gặp lại', '') + f' [{pool.today()}] {new.title};').strip()
    for k in ('Luật', 'Root cause'):
        if new.fields.get(k) and new.fields[k] not in old.fields.get(k, ''):
            old.fields[k] = (old.fields.get(k, '') + ' ' + new.fields[k]).strip()
    for t in new.tags:
        if t not in old.tags:
            old.tags.append(t)
    if gate_file:
        old.fields['Cổng'] = install_gate(old.id, gate_file, old.title, merge=True)
    brain.save(old)
    brain.reindex(quiet=True)
    note(args, 'fuse', into=old.id, title=new.title, seen=old.fields['Lần gặp'], gate=bool(gate_file))
    print(f'Đã GỘP vào {old.id} (+{len(added)} sự kiện, lần gặp {old.fields["Lần gặp"]}): {old.path}')
    return old


KLOCK = '.index/write'


def install_gate(mid, gate_file, title, merge=False):
    g = json.loads(Path(gate_file).read_text())
    g['id'] = mid
    g.setdefault('title', title)
    dest = gates.gates_dir() / f'{mid}.json'
    dest.parent.mkdir(parents=True, exist_ok=True)
    backup = dest.read_text() if dest.exists() else None
    if merge and backup:
        cur = json.loads(backup)
        cur['rules'] = cur.get('rules', []) + g.get('rules', [])
        cur['tests'] = cur.get('tests', []) + g.get('tests', [])
        g = cur
    dest.write_text(json.dumps(g, ensure_ascii=False, indent=2) + '\n')
    n, errs = gates.selftest(mid)
    if errs:  # cổng chưa chứng minh được là chặn đúng thì không được vào hook
        dest.write_text(backup) if backup else dest.unlink()
        raise SystemExit(checks.say('learn.gate_proof', 'Cổng không qua ca thử, chưa ghi gì:\n- ' + '\n- '.join(errs)))
    return f'gates/{mid}.json'


def cmd_know_add(args):
    write_entry(args, 'K', {'Nguồn': args.source or (Session.find(args.session) or type('x', (), {'id': 'cli'})).id})


def cmd_mistake_add(args):
    if not args.gate and not args.no_gate and not args.fuse:
        raise SystemExit(checks.say('learn.two_forms', 'Sai lầm có hai dạng: văn bản + cổng. Đưa --gate <file.json> (xem lib/gates.py), hoặc --no-gate "vì sao không máy kiểm được".'))
    sess = Session.find(args.session)
    write_entry(args, 'M', {'Bối cảnh': args.context, 'Đã làm sai': args.wrong, 'Root cause': args.cause, 'Luật': args.rule,
                            'Nguồn': args.source or (sess.id if sess else 'cli')}, gate_file=args.gate)
    if sess:
        sess.log(f'Ghi sai lầm: {args.title}')


def cmd_fuse(args):
    """Gộp hai entry có sẵn: nguồn → SUPERSEDED, sự kiện + lần gặp + cổng dồn về đích."""
    src, dst = brain.load(args.src), brain.load(args.into)
    if src.kind != dst.kind or src.id == dst.id:
        raise SystemExit(checks.say('learn.same_kind', 'Chỉ gộp hai entry khác nhau, cùng loại.'))
    have = {e.strip().lower() for e in dst.events}
    dst.events += [e for e in src.events if e.strip().lower() not in have]
    dst.fields['Lần gặp'] = str(int(dst.fields.get('Lần gặp', '1')) + int(src.fields.get('Lần gặp', '1')))
    dst.fields['Gặp lại'] = (dst.fields.get('Gặp lại', '') + f' [{src.date}] {src.id}: {src.title};').strip()
    sg, dg = gates.gates_dir() / f'{src.id}.json', gates.gates_dir() / f'{dst.id}.json'
    if sg.exists():
        install_gate(dst.id, sg, dst.title, merge=True)
        sg.unlink()
        dst.fields['Cổng'] = f'gates/{dst.id}.json'
    src.fields['Trạng thái'] = f'SUPERSEDED → {dst.id}'
    brain.save(src)
    brain.save(dst)
    brain.reindex(quiet=True)
    print(f'{src.id} → SUPERSEDED, đã gộp vào {dst.id} (lần gặp {dst.fields["Lần gặp"]}).')


def cmd_status(args):
    """Đổi trạng thái entry (RESOLVED / SUPERSEDED → X): không xoá, chỉ đổi trạng thái."""
    e = brain.load(args.id)
    e.fields['Trạng thái'] = args.status + (f' → {args.by}' if args.by else '') + (f' ({args.note})' if args.note else '')
    brain.save(e)
    brain.reindex(quiet=True)
    print(f"{e.id}: {e.fields['Trạng thái']}")


# ---------- gates ----------

def cmd_gate_test(args):
    n, errs = gates.selftest(args.id)
    if not args.id:  # sổ đăng ký chốt dựng sẵn phải khớp mã nguồn (lib/checks.py)
        errs += checks.selftest() + show.selftest()
    for e in errs:
        print('FAIL', e)
    print(f'{n} cổng + {len(checks.CHECKS)} chốt dựng sẵn, {len(errs)} lỗi')
    sys.exit(1 if errs else 0)


def cmd_gate_check(args):
    blocked = gates.evaluate(args.tool, json.loads(args.input), {'status': args.status})
    for gid, msg in blocked:
        print(f'BLOCK {gid}: {msg}')
    print('→ bị chặn' if blocked else '→ cho qua')


def story_of(args):
    """Ba câu lời thường (đang làm gì → chuyện gì xảy ra → kết quả cho user) của `effect` / `gate oan`; sai luật thì dừng, nói rõ câu nào."""
    errs = effect.story_problems(args.doing, args.happened, args.result)
    if errs:
        raise SystemExit(checks.say('story.plain', 'Kể cho người KHÔNG theo dõi phiên: ba câu lời thường, không mã / tên file / thuật ngữ.\n- ' + '\n- '.join(errs)))
    return {'doing': args.doing.strip(), 'happened': args.happened.strip(), 'result': args.result.strip()}


def cmd_gate_oan(args):
    """Lần chặn gần nhất của cổng này là chặn OAN: ghi vào sổ để biên bản thấy cả cái giá của flow. Chỉ gọi sau khi đã sửa cổng + thêm ca thử."""
    sess = need_session(args)
    n, errs = gates.selftest(args.id)
    if errs:
        raise SystemExit(checks.say('story.gate_fixed', 'Cổng đang đỏ — sửa cổng + ca thử cho xanh trước:\n- ' + '\n- '.join(errs)))
    e = effect.mark_oan(sess, args.id, args.note or '', story_of(args))
    print(f"đã ghi: lần chặn lúc {e['at']} của {args.id} là chặn oan" if e else f'Sổ của phiên không có lần chặn nào của {args.id} chưa đánh dấu.')


def cmd_effect(args):
    """Điều flow đã giúp mà máy không tự biết (nhờ bài học nào mà tránh / bắt / đỡ được gì). Biên bản ghi rõ đây là lời agent tự nhận."""
    sess = need_session(args)
    if args.ref:
        brain.load(args.ref)  # id phải có thật
    sess.event('effect', text=args.text or '', ref=args.ref or '', story=story_of(args))
    print('đã ghi vào sổ sự kiện')


def cmd_events(args):
    sess = need_session(args)
    if args.action == 'backfill':
        n = effect.backfill(sess, args.transcript)
        print(f'đã nạp {n} sự kiện từ transcript')
    s = effect.summary([sess.id])
    print(f"cổng chặn {len(s['blocks'])} lần ({s['blocks_oan']} oan) · chặn sửa code khi thiếu goal/recall {s['guards']} · giữ lại khi định dừng {s['stop_blocks']} · "
          f"nạp lại sau auto-compact {s['compacts']} · bài học cũ đã nạp {len(s['recalled'])} · ghi mới {len(s['learned'])} · gộp {len(s['fused'])} · điều flow giúp {len(s['effects'])}")
    for b in s['blocks']:
        print(f"  {b['at'][11:16]} {','.join(b['gates'])} {'[OAN] ' if b['oan'] is not None else ''}{b['what'][:110]}")


# ---------- log / wait / trash / qc ----------

def cmd_log(args):
    need_session(args).log(args.text, args.files, args.next)
    print('đã ghi nhật ký')


def cmd_wait(args):
    sess = need_session(args)
    (sess.dir / 'wait.flag').write_text(args.reason)
    sess.log(f'Dừng có chủ đích: {args.reason}')
    print('Lần dừng kế tiếp được phép (một lần).')


def cmd_trash(args):
    sess = need_session(args)
    items = sess.trash
    if args.action == 'add':
        item = {'id': len(items) + 1, 'what': args.what, 'keep': args.keep, 'at': pool.now(), 'done': False}
        items.append(item)
        sess.save_trash(items)
        print(f"#{item['id']} vào sổ rác" + (' (giữ tới khi GOAL xong)' if args.keep == 'complete' else ''))
    elif args.action == 'done':
        for it in items:
            if str(it['id']) in args.what.split(','):
                it['done'], it['done_at'], it['proof'] = True, pool.now(), args.proof or ''
        sess.save_trash(items)
        print('đã đánh dấu dọn')
    else:
        for it in items:
            print(f"#{it['id']} [{'đã dọn' if it['done'] else 'CHƯA'}] {it['what']}" + (f" (giữ: {it['keep']})" if it.get('keep') else ''))


def qc_brief(sess, lanes, lane):
    """Đầu vào chuẩn cho sub-agent QC của một làn (`qc-<làn>`): lời user nguyên văn + phạm vi diff, không thêm lời của agent code."""
    if lane not in lanes:
        raise SystemExit(checks.say('qc.lane', f"Làn lạ: {lane}. Có: {', '.join(lanes)}"))
    lines = [f'Spawn sub-agent `qc-{lane}` (context sạch) và đưa NGUYÊN khối dưới, không thêm tóm tắt hay lời giải thích:', '',
             'REQUEST (lời user nguyên văn):']
    lines += [f"- {u['id']}: {u['text']}" for u in sess.goal.get('requests', [])]
    repos = pool.config().get('repos') or ['.']
    lines.append('SCOPE (diff so với HEAD + file mới chưa track, từng repo):')
    lines += [f'- git -C {(pool.ROOT / r).as_posix()} diff HEAD  ·  git -C {(pool.ROOT / r).as_posix()} status --porcelain' for r in repos]
    env = pool.config().get('qc_env')
    if env:
        lines.append(f'ENV: {env}')
    print('\n'.join(lines))


def cmd_qc(args):
    sess = need_session(args)
    qc = sess.qc or {'round': 1, 'lanes': {}}
    lanes = pool.config()['qc_lanes']
    if args.action == 'brief':
        return qc_brief(sess, lanes, args.lane)
    if args.action == 'record':
        if args.lane not in lanes:
            raise SystemExit(checks.say('qc.lane', f"Làn lạ: {args.lane}. Có: {', '.join(lanes)}"))
        if args.verdict == 'PASS' and not args.evidence:
            raise SystemExit(checks.say('qc.evidence', 'PASS phải kèm --evidence (report/ảnh/log đã TỰ mở ra đọc lại).'))
        qc.setdefault('lanes', {})[args.lane] = {'verdict': args.verdict, 'at': pool.now(), 'evidence': args.evidence or [], 'issues': args.issue or [], 'runner': args.runner or ''}
        sess.save_qc(qc)
    for ln in lanes:
        r = qc.get('lanes', {}).get(ln)
        print(f"{ln:22} {r['verdict'] if r else '—'}" + (f"  ({len(r['issues'])} issue)" if r and r['issues'] else ''))
        for i in (r or {}).get('issues', []):
            print(f'    · {i}')


# ---------- report / init / misc ----------

def stale_reports(skip=()):
    """Biên bản có trạng thái ghi trong sổ lệch thực tế (lib/report.py reality), trừ các slug `skip`: ['slug: đang ghi X, thật ra Y']."""
    from lib import report
    name = lambda st: report.STATUS.get(st, (st or 'trống', ''))[0]
    return [f'`{slug}` đang ghi "{name(was)}", thực tế "{name(real)}"' for slug, was, real in report.stale() if slug not in skip]


def cmd_report(args):
    from lib import report
    if args.action == 'new':
        sess = Session.find(getattr(args, 'session', None))
        goal = sess.goal if sess else None
        had = goal_reports(goal) if goal and goal['status'] != 'COMPLETED' else []
        if had:
            raise SystemExit(checks.say('goal.one_report', f"Việc đang làm ({goal['title']}) đã có biên bản {', '.join(had)}. Sửa tiếp report.json của nó theo góp ý rồi `solid report build {had[0]}`; không tạo biên bản mới."))
        report.new(args.slug, args.title, args.version, args.kind)
    elif args.action == 'sync':
        fixed = report.sync()
        for slug, was, real in fixed:
            print(f'{slug}: {report.STATUS.get(was, (was, ""))[0]} → {report.STATUS.get(real, (real, ""))[0]}')
        print(f'{len(fixed)} biên bản đã đưa về đúng trạng thái thật' if fixed else 'sổ đã khớp thực tế')
    else:
        report.build(args.slug)


def cmd_blueprint(args):
    """Dựng bài thiết kế (HTML tự chứa + PDF) để mang sang dự án khác: <root>/solid-blueprint/ hoặc thư mục chỉ định."""
    if not (pool.ENGINE / 'blueprint').exists():
        raise SystemExit('Bản engine này không kèm bài thiết kế; đọc tài liệu hướng dẫn đi kèm gói.')
    sys.path.insert(0, str(pool.ENGINE / 'blueprint'))
    import build as blueprint
    blueprint.build(args.out or pool.ROOT / 'solid-blueprint', pdf=not args.no_pdf)


def cmd_reindex(args):
    changed, gone, offline = brain.reindex(rebuild=args.rebuild)
    print(f'index: {changed} entry nhúng lại, {gone} xoá' + (f' — CẢNH BÁO {offline}' if offline else ''))


def session_rows():
    """Mọi workbench của pool, mới nhất trước: (thư mục, goal, lần ghi cuối)."""
    base = pool.POOL / 'sessions'
    rows = []
    for d in base.iterdir() if base.exists() else []:
        if not d.is_dir():
            continue
        goal = pool.read_json(d / 'goal.json') or {}
        last = max((f.stat().st_mtime for f in d.iterdir() if f.is_file()), default=d.stat().st_mtime)
        rows.append((d, goal, last))
    return sorted(rows, key=lambda r: -r[2])


def cmd_session(args):
    if args.action == 'list':
        import time as _t
        for d, goal, last in session_rows()[:args.limit]:
            meta = pool.read_json(d / 'session.json', {}) or {}
            print(f"{d.name}  [{goal.get('status', '—')}]  {goal.get('title', '(chưa có GOAL)')[:70]}  · {meta.get('cli', '?')} · sửa lần cuối {_t.strftime('%Y-%m-%d %H:%M', _t.localtime(last))}")
        return
    if args.action == 'new':
        # CLI không có hook và không có id phiên (AGY…): tự cấp một id, mọi lệnh sau phải kèm `--session <id>`.
        import uuid
        sid = args.target or uuid.uuid4().hex
        sess = Session.find(sid, create=True, meta={'source': 'cli', 'cli': args.cli or 'agy', 'cwd': os.getcwd()})
        print(f'Phiên mới: {sid}\nWorkbench: {sess.id}\nMọi lệnh sau: `{pool.CLI} --session {sid} <lệnh>`')
        return
    if args.action == 'resume':
        # Nối phiên hiện tại (CLI khác, id khác) vào workbench cũ: phiên Codex hôm qua, phiên Claude hôm nay, cùng một việc.
        sid = pool.current_session_id(getattr(args, 'session', None))
        if not sid:
            raise SystemExit('Không biết id phiên hiện tại: Claude/Codex tự có; CLI khác thì chạy `session new` trước rồi kèm `--session <id>`.')
        if not args.target:
            raise SystemExit('Cần tên workbench cũ: `session list` để xem.')
        base = pool.POOL / 'sessions'
        hit = [d for d, _, _ in session_rows() if d.name == args.target or d.name.endswith('-' + args.target)]
        if len(hit) != 1:
            raise SystemExit(f'Không tìm thấy đúng một workbench khớp `{args.target}` ({len(hit)} kết quả). `session list` để xem.')
        mine = pool.session_dir(sid)
        if mine and mine != hit[0] and (mine / 'goal.json').exists():
            raise SystemExit(f'Phiên này đã có workbench riêng có GOAL ({mine.name}); không nối đè.')
        with pool.locked(base / 'aliases.json'):
            aliases = pool.read_json(base / 'aliases.json', {}) or {}
            aliases[sid] = hit[0].name
            pool.write_json(base / 'aliases.json', aliases)
        sess = Session(hit[0])
        sess.log(f'Phiên {sid[:8]} ({args.cli or "?"}) nối tiếp workbench này')
        sess.set_meta(legacy=False)
        print(hooks.brief(sess))
        return
    sess = need_session(args)
    if args.action == 'adopt':
        sess.set_meta(legacy=False, adopted=pool.now())
        print(f'Phiên {sess.id} giờ chạy theo workflow SOLID.')
    print(json.dumps(sess.meta, ensure_ascii=False, indent=2))


def cmd_doctor(args):
    ok = True
    try:
        v = brain.embed(['kiểm tra'])
        print(f'embedding: OK ({len(v[0])} chiều)')
    except brain.BrainOffline as e:
        ok = False
        print(f'embedding: OFFLINE — {e}')
    n, errs = gates.selftest()
    errs += checks.selftest() + show.selftest()
    print(f'chốt tự động: {n} cổng sai lầm + {len(checks.CHECKS)} chốt dựng sẵn, {len(errs)} lỗi')
    ok = ok and not errs
    st = pool.ROOT / '.claude' / 'settings.json'
    wired = st.exists() and '.solid/solid.py' in st.read_text()
    print(f"hook Claude Code: {'đã nối' if wired else 'CHƯA nối (.claude/settings.json)'}")
    print(f"entry: {len(brain.load_all('K'))} kiến thức, {len(brain.load_all('M'))} sai lầm")
    sys.exit(0 if ok and wired else 1)


def cmd_init(args):
    """Bê workflow sang project khác: chép engine, dựng pool rỗng, nối hook, sinh luật lõi."""
    target = Path(args.target).resolve()
    target.mkdir(parents=True, exist_ok=True)
    eng = target / '.solid'
    if eng.resolve() != pool.ENGINE:
        shutil.copytree(pool.ENGINE, eng, dirs_exist_ok=True, ignore=shutil.ignore_patterns('__pycache__'))
    tp = pool.ENGINE / 'template'
    pl = target / 'workbench-pool'
    for sub in ('knowledge', 'mistakes/gates', 'sessions', 'reports', 'project'):
        (pl / sub).mkdir(parents=True, exist_ok=True)
    name = args.project or target.name
    if not (pl / 'config.json').exists():
        cfg = json.loads((tp / 'config.json').read_text())
        cfg['project'] = name
        pool.write_json(pl / 'config.json', cfg)
    if not (pl / 'project' / 'PROJECT.md').exists():
        (pl / 'project' / 'PROJECT.md').write_text((tp / 'PROJECT.md').read_text().replace('{{project}}', name))
    for g in (tp / 'gates').glob('*.json'):
        if not (pl / 'mistakes' / 'gates' / g.name).exists():
            shutil.copy(g, pl / 'mistakes' / 'gates' / g.name)
            shutil.copy(tp / 'gates' / f'{g.stem}.md', pl / 'mistakes' / f'{g.stem}.md')
    settings = target / '.claude' / 'settings.json'
    cur = pool.read_json(settings, {}) or {}
    cur['hooks'] = json.loads((tp / 'hooks.json').read_text(encoding='utf-8').replace('py -3 -X utf8', pool.PYTHON))['hooks']
    pool.write_json(settings, cur)
    install_qc_agents(target)
    install_codex_hooks(target)
    wire(target)
    codex = 'hook đã đặt ở .codex/hooks.json — mở Codex trong thư mục project một lần, chọn Trust cho project và cho hooks'
    print(f'SOLID đã cài vào {target}\n  1. Sửa {pl}/project/PROJECT.md (project là gì, lệnh chạy, điều cấm) rồi `{pool.CLI} wire`.\n'
          f'  2. Sửa {pl}/config.json: product_paths, repos, làn QC (mỗi làn một sub-agent `qc-<làn>` trong .claude/agents, rồi `{pool.CLI} agents`), địa chỉ model embedding.\n'
          f'  3. Dùng Codex: {codex}.\n'
          f'  4. Nút "OK rồi" trên biên bản: chạy nền `{pool.PYTHON} .solid/book-server.py`.\n  5. Mở phiên agent mới trong thư mục đó.')


AGY_QC_TOOLS = '[read_file, write_file, run_command, manage_task, search_web]'  # QC chỉ đọc code; write_file để ghi report / ảnh vào thư mục tạm


def install_codex_hooks(target):
    """Hook Codex của project: `.codex/hooks.json` (định dạng giống Claude) + bật tính năng hooks. Codex chỉ chạy chúng sau khi user bấm Trust
    một lần trong phiên tương tác; khai bằng TOML trong config.toml của project thì Codex không chạy."""
    disp = (target / '.solid' / 'codex' / 'dispatch.py').as_posix()
    run = lambda ev, t: [{'hooks': [{'type': 'command', 'command': f'{pool.PYTHON} {disp} {ev}', 'timeout': t}]}]
    hooks = {'SessionStart': run('session-start', 20), 'UserPromptSubmit': run('prompt', 10),
             'PreToolUse': [{'matcher': '^(Bash|shell|shell_command|apply_patch)$', **run('pre-tool', 10)[0]}], 'Stop': run('stop', 15)}
    d = target / '.codex'
    d.mkdir(parents=True, exist_ok=True)
    (d / 'hooks.json').write_text(json.dumps({'hooks': hooks}, indent=2) + '\n', encoding='utf-8')
    cfg = d / 'config.toml'
    if not cfg.exists() or 'hooks = true' not in cfg.read_text(encoding='utf-8'):
        with open(cfg, 'a', encoding='utf-8') as fh:
            fh.write('\n[features]\nhooks = true\n')


def install_qc_agents(target):
    """Sub-agent QC `qc-<làn>` (context sạch) cho cả ba CLI. Nguồn duy nhất: `.claude/agents/qc-*.md` của project (thiếu thì chép mẫu từ template,
    không ghi đè bản project đã sửa). Bản Codex (`.codex/agents/*.toml`) và AGY (plugin `.agents/plugins/solid/agents/*.md`) SINH LẠI từ nguồn mỗi lần:
    bỏ `model` / `effort` để kế thừa model + effort của phiên chính; Claude giữ đúng frontmatter của nguồn (vd `model: sonnet`, `effort: high`)."""
    claude = target / '.claude' / 'agents'
    fresh = not list(claude.glob('qc-*.md'))  # project chưa có QC riêng: chép bộ mẫu
    for src in sorted((pool.ENGINE / 'template' / 'agents').glob('*.md')):
        if fresh and not (claude / src.name).exists():
            claude.mkdir(parents=True, exist_ok=True)
            shutil.copy(src, claude / src.name)
    for md in sorted(claude.glob('qc-*.md')):
        text = md.read_text(encoding='utf-8').replace('\r\n', '\n')
        head, body = text.split('\n---\n', 1)
        meta = dict(line.split(': ', 1) for line in head.strip('-\n').splitlines() if ': ' in line)
        toml = target / '.codex' / 'agents' / f'{md.stem}.toml'
        toml.parent.mkdir(parents=True, exist_ok=True)
        toml.write_text(f'name = {json.dumps(meta["name"])}\ndescription = {json.dumps(meta["description"], ensure_ascii=False)}\n'
                        f'developer_instructions = {json.dumps(body.lstrip(), ensure_ascii=False)}\n', encoding='utf-8')
        agy = target / '.agents' / 'plugins' / 'solid' / 'agents' / md.name
        agy.parent.mkdir(parents=True, exist_ok=True)
        agy.write_text(f'---\nname: {meta["name"]}\ndescription: {meta["description"]}\nsubagent: true\nmainAgent: false\ntools: {AGY_QC_TOOLS}\n---\n\n'
                       + body.lstrip(), encoding='utf-8')
    install_agy(target)


def install_agy(target):
    """Plugin AGY của project (`.agents/plugins/solid/`): manifest + hook (lib: .solid/agy/dispatch.py). AGY tự nạp plugin trong `.agents/plugins/`."""
    dest = target / '.agents' / 'plugins' / 'solid'
    dest.mkdir(parents=True, exist_ok=True)
    for name in ('plugin.json', 'hooks.json'):
        shutil.copy(pool.ENGINE / 'template' / 'agy' / name, dest / name)


def cmd_agents(args):
    install_qc_agents(pool.ROOT)
    print('đã sinh lại sub-agent QC cho Codex (.codex/agents) và AGY (.agents/plugins/solid) từ .claude/agents/qc-*.md + hook AGY')


def wire(root=None):
    """Sinh AGENTS.md = luật lõi (template) + phần riêng của project; CLAUDE.md trỏ vào AGENTS.md."""
    root = Path(root or pool.ROOT)
    core = (root / '.solid' / 'template' / 'AGENTS.core.md').read_text(encoding='utf-8').replace('{{cli}}', pool.CLI)
    proj = root / 'workbench-pool' / 'project' / 'PROJECT.md'
    cfg = pool.read_json(root / 'workbench-pool' / 'config.json', {}) or {}
    text = core.replace('{{project}}', cfg.get('project', root.name)) + '\n' + (proj.read_text(encoding='utf-8') if proj.exists() else '')
    head = f'<!-- Sinh bởi `{pool.CLI} wire` từ .solid/template/AGENTS.core.md + workbench-pool/project/PROJECT.md. Đừng sửa tay file này. -->\n'
    (root / 'AGENTS.md').write_text(head + text, encoding='utf-8')
    (root / 'CLAUDE.md').write_text('@AGENTS.md\n', encoding='utf-8')
    # AGY đọc cả AGENTS.md lẫn GEMINI.md: bản chép đầy đủ sẽ nạp luật hai lần vào ngân sách luật của nó, nên GEMINI.md chỉ trỏ sang.
    (root / 'GEMINI.md').write_text('Luật làm việc của project nằm ở `AGENTS.md` (cùng thư mục). Đọc hết file đó trước dòng code đầu tiên.\n', encoding='utf-8')
    return root / 'AGENTS.md'


def cmd_wire(args):
    print(f'đã sinh {wire()}')


def main():
    ap = argparse.ArgumentParser(prog='solid', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--session', help='session id (mặc định: SOLID_SESSION / CLAUDE_CODE_SESSION_ID)')
    sub = ap.add_subparsers(dest='cmd', required=True)

    h = sub.add_parser('hook')
    h.add_argument('event', choices=list(hooks.HANDLERS))
    h.set_defaults(fn=lambda a: hooks.run(a.event))

    sub.add_parser('brief').set_defaults(fn=goal_show)
    sub.add_parser('reread', help='sau auto-compact: đọc lại đủ sự thật của phiên, từng phần (bắt buộc — hook chặn mọi việc khác tới phần cuối)').set_defaults(fn=cmd_reread)

    g = sub.add_parser('goal').add_subparsers(dest='action', required=True)
    p = g.add_parser('set'); p.add_argument('title', nargs='?'); p.add_argument('--request', action='append'); p.add_argument('--request-file', action='append')
    p.add_argument('--clarified', action='append'); p.add_argument('--add', action='store_true'); p.set_defaults(fn=goal_set)
    g.add_parser('show').set_defaults(fn=goal_show)
    p = g.add_parser('ship'); p.add_argument('--summary'); p.add_argument('--summary-file'); p.add_argument('--report', required=True)
    p.add_argument('--checked', action='append'); p.add_argument('--no-lesson'); p.add_argument('--no-knowledge'); p.add_argument('--unverified', action='append'); p.add_argument('--media', action='append'); p.add_argument('--dev'); p.set_defaults(fn=goal_ship)
    p = sub.add_parser('show'); p.add_argument('text', nargs='?'); p.add_argument('--media', action='append'); p.add_argument('--req', action='append')
    p.add_argument('--dev-port'); p.add_argument('--no-dev'); p.set_defaults(fn=cmd_show)
    p = g.add_parser('feedback'); p.add_argument('text', nargs='?'); p.add_argument('--file'); p.set_defaults(fn=goal_feedback)
    p = g.add_parser('approve'); p.add_argument('--requeue', action='store_true'); p.set_defaults(fn=goal_approve)
    p = g.add_parser('qc-fail'); p.add_argument('text'); p.set_defaults(fn=goal_qc_fail)
    p = g.add_parser('complete'); p.add_argument('--no-qc'); p.set_defaults(fn=goal_complete)
    p = g.add_parser('block'); p.add_argument('text'); p.set_defaults(fn=goal_block)
    g.add_parser('resume').set_defaults(fn=goal_resume)

    p = sub.add_parser('recall'); p.add_argument('query', nargs='+'); p.add_argument('-k', type=int, default=5); p.add_argument('--append', action='store_true'); p.set_defaults(fn=cmd_recall)
    p = sub.add_parser('search'); p.add_argument('query'); p.add_argument('--kind', choices=['K', 'M']); p.add_argument('-k', type=int, default=8); p.add_argument('--all', action='store_true'); p.set_defaults(fn=cmd_search)

    def entry_args(p):
        p.add_argument('--title', required=True); p.add_argument('--tag', action='append'); p.add_argument('--event', action='append')
        p.add_argument('--source'); p.add_argument('--fuse'); p.add_argument('--distinct')

    k = sub.add_parser('know').add_subparsers(dest='action', required=True)
    p = k.add_parser('add'); entry_args(p); p.set_defaults(fn=cmd_know_add)
    m = sub.add_parser('mistake').add_subparsers(dest='action', required=True)
    p = m.add_parser('add'); entry_args(p); p.add_argument('--context'); p.add_argument('--wrong'); p.add_argument('--cause'); p.add_argument('--rule', required=True)
    p.add_argument('--gate'); p.add_argument('--no-gate'); p.set_defaults(fn=cmd_mistake_add)
    p = sub.add_parser('status'); p.add_argument('id'); p.add_argument('status', choices=['ACTIVE', 'RESOLVED', 'SUPERSEDED', 'RETIRED']); p.add_argument('--by'); p.add_argument('--note'); p.set_defaults(fn=cmd_status)

    p = sub.add_parser('fuse'); p.add_argument('src'); p.add_argument('into'); p.set_defaults(fn=cmd_fuse)

    gt = sub.add_parser('gate').add_subparsers(dest='action', required=True)
    p = gt.add_parser('test'); p.add_argument('id', nargs='?'); p.set_defaults(fn=cmd_gate_test)
    p = gt.add_parser('check'); p.add_argument('--tool', required=True); p.add_argument('--input', required=True); p.add_argument('--status'); p.set_defaults(fn=cmd_gate_check)
    def story_args(p):
        p.add_argument('--doing', help='lúc đó đang làm gì (lời thường)'); p.add_argument('--happened', help='chuyện gì xảy ra')
        p.add_argument('--result', help='kết quả cho user')
    p = gt.add_parser('oan'); p.add_argument('id'); p.add_argument('note', nargs='?'); story_args(p); p.set_defaults(fn=cmd_gate_oan)
    p = sub.add_parser('effect'); p.add_argument('text', nargs='?'); p.add_argument('--ref'); story_args(p); p.set_defaults(fn=cmd_effect)
    p = sub.add_parser('events'); p.add_argument('action', choices=['show', 'backfill']); p.add_argument('transcript', nargs='?'); p.set_defaults(fn=cmd_events)

    p = sub.add_parser('log'); p.add_argument('text'); p.add_argument('--files', nargs='*'); p.add_argument('--next'); p.set_defaults(fn=cmd_log)
    p = sub.add_parser('wait'); p.add_argument('reason'); p.set_defaults(fn=cmd_wait)
    p = sub.add_parser('trash'); p.add_argument('action', choices=['add', 'done', 'list']); p.add_argument('what', nargs='?', default=''); p.add_argument('--keep', choices=['complete']); p.add_argument('--proof'); p.set_defaults(fn=cmd_trash)
    p = sub.add_parser('qc'); p.add_argument('action', choices=['brief', 'record', 'status']); p.add_argument('lane', nargs='?'); p.add_argument('verdict', nargs='?', choices=['PASS', 'FAIL'])
    p.add_argument('--evidence', action='append'); p.add_argument('--issue', action='append'); p.add_argument('--runner'); p.set_defaults(fn=cmd_qc)
    p = sub.add_parser('report'); p.add_argument('action', choices=['new', 'build', 'sync']); p.add_argument('slug', nargs='?'); p.add_argument('--title'); p.add_argument('--version'); p.add_argument('--kind', default='handover', choices=['handover', 'release', 'workflow']); p.set_defaults(fn=cmd_report)
    p = sub.add_parser('blueprint'); p.add_argument('out', nargs='?'); p.add_argument('--no-pdf', action='store_true'); p.set_defaults(fn=cmd_blueprint)
    p = sub.add_parser('reindex'); p.add_argument('--rebuild', action='store_true'); p.set_defaults(fn=cmd_reindex)
    p = sub.add_parser('session'); p.add_argument('action', choices=['adopt', 'info', 'list', 'new', 'resume']); p.add_argument('target', nargs='?')
    p.add_argument('--cli', help='claude | codex | agy'); p.add_argument('--limit', type=int, default=15); p.set_defaults(fn=cmd_session)
    sub.add_parser('doctor').set_defaults(fn=cmd_doctor)
    sub.add_parser('wire').set_defaults(fn=cmd_wire)
    sub.add_parser('agents', help='sinh lại sub-agent QC cho Codex + AGY từ .claude/agents/qc-*.md, cài plugin hook AGY').set_defaults(fn=cmd_agents)
    p = sub.add_parser('init'); p.add_argument('target'); p.add_argument('--project'); p.set_defaults(fn=cmd_init)

    # Hook gọi sai tham số (vd cấu hình cũ truyền thêm `--cli claude`) KHÔNG được chặn phiên: argparse thoát mã 2, mà Claude Code coi
    # mã 2 ở hook Stop là "không cho dừng" → agent lặp vô hạn, đốt hết token (2026-11-30, một phiên lặp 192 lần).
    try:
        args, extra = ap.parse_known_args()
    except SystemExit:
        if sys.argv[1:2] == ['hook']:
            sys.exit(0)
        raise
    if extra and args.cmd != 'hook':
        ap.error(f'tham số lạ: {" ".join(extra)}')
    args.fn(args)
    if args.cmd == 'goal' and getattr(args, 'action', '') not in ('show',):
        # Việc vừa đổi trạng thái (giao, góp ý, ưng, đóng…): biên bản của nó đổi trạng thái theo ngay, không chờ ai nhớ sửa tay.
        try:
            from lib import report
            report.sync()
        except SystemExit as e:
            print(f'CẢNH BÁO: chưa đồng bộ được trạng thái biên bản — {e}')


if __name__ == '__main__':
    main()
