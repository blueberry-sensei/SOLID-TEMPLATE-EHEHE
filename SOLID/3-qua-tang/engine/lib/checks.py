"""SOLID · checks: sổ đăng ký các chốt DỰNG SẴN của bộ máy — mọi chỗ hook / CLI tự từ chối, ngoài các cổng sai lầm (`mistakes/gates/*.json`).

Vì sao có file này: user muốn MỘT trang liệt kê đủ mọi chốt tự động và trang đó không được lệch với thực tế. Nên chỗ nào trong engine từ chối
một việc thì câu từ chối phải đi qua `say('<id>', '<câu>')`, và id phải có ở `CHECKS` kèm một câu lời thường. `selftest()` quét mã nguồn engine:
id dùng mà chưa đăng ký, hoặc đăng ký mà không còn chỗ nào dùng → đỏ (`solid gate test`, `solid doctor`, và `solid goal ship` đều chạy nó).
Trang `workbench-pool/reports/_gates/index.html` (lib/report.py build_gates) sinh thẳng từ `CHECKS` + file cổng, hook dựng lại mỗi lượt.

Tiền tố của id = lúc chốt chạy (`WHEN`).
"""
import re

from . import pool

WHEN = {
    'pre': 'Trước mỗi lệnh và mỗi lần sửa file',
    'stop': 'Khi agent định dừng lượt',
    'goal': 'Khi mở việc hoặc nhận lời mới của user',
    'show': 'Khi cho user xem sớm, lúc đang làm dở',
    'ship': 'Khi giao hàng cho user',
    'complete': 'Khi đóng việc',
    'learn': 'Khi ghi bài học',
    'story': 'Khi kể flow đã giúp gì, chặn nhầm gì',
    'qc': 'Khi ghi kết quả kiểm nặng',
}

CHECKS = {
    'pre.gate': 'Lệnh khớp một chốt theo bài học (bảng phía trên) thì bị từ chối trước khi chạy.',
    'pre.reread': 'Vừa auto-compact mà chưa đọc lại đủ sự thật của phiên (lời user nguyên văn, trạng thái phát hành từ git, nhật ký) thì mọi lệnh đều bị chặn, trừ lệnh đọc lại.',
    'pre.goal': 'Chưa mở việc, hoặc việc không ở trạng thái "đang làm", thì chưa được sửa code sản phẩm.',
    'pre.recall': 'Chưa đọc lại bài học cũ cho việc này thì chưa được sửa code sản phẩm.',
    'pre.show_due': 'Làm quá hạn (mặc định 90 phút) mà user chưa được nhìn thứ gì thì chưa được sửa code sản phẩm, cũng chưa được commit: phải cho xem trước.',
    'stop.reread': 'Vừa auto-compact mà chưa đọc lại đủ sự thật của phiên thì agent không được dừng hay trả lời.',
    'stop.in_process': 'Việc đang làm dở thì agent không được dừng: làm tiếp tới khi giao được, hoặc nói rõ đang chờ gì.',
    'stop.trash_after_ship': 'Đã giao hàng mà đồ thử (máy ảo, bản chạy thử, file tạm) chưa dọn thì chưa được nghỉ.',
    'stop.qc_missing': 'Đang kiểm nặng mà chưa đủ kết quả mọi làn thì chưa được nghỉ, cũng không được sửa lẻ từng làn.',
    'stop.qc_fail': 'Có làn kiểm rớt: phải gom mọi lỗi, sửa một lần rồi tự kiểm lại.',
    'stop.qc_pass': 'Mọi làn kiểm đã đạt: phải đóng việc và gửi biên bản bản cuối, không để lửng.',
    'stop.trash_done': 'Việc đã đóng mà còn đồ thử chưa dọn thì chưa được nghỉ.',
    'goal.one': 'Một phiên một việc: việc cũ chưa đóng thì không mở việc khác hẳn.',
    'goal.feedback': 'Lời mới của user sau khi đã giao hàng phải được ghi là góp ý, nguyên văn.',
    'goal.stale_reports': 'Sổ ghi sai về việc cũ (bản đã phát hành mà còn ghi "chờ nghiệm thu"…) thì phải đưa sổ về đúng thực tế trước khi mở việc mới.',
    'goal.one_report': 'Một việc chỉ có một biên bản: vòng góp ý sau sửa tiếp đúng biên bản đã giao, không tạo biên bản mới.',
    'goal.verbatim': 'Mở việc phải kèm lời user nguyên văn, không diễn giải.',
    'show.plain': 'Cho xem sớm phải kèm một câu lời thường: user dùng thử được gì.',
    'show.media': 'Cho xem sớm phải kèm ảnh hoặc video là file có thật, đường dẫn tuyệt đối.',
    'show.dev': 'Dự án có app chạy được: cho xem sớm phải kèm bản chạy thử đang mở thật, hoặc nói rõ vì sao chưa có.',
    'show.req': 'Cho xem sớm chỉ gắn với những yêu cầu có trong việc đang làm.',
    'ship.summary': 'Phải có báo cáo ngắn viết cho người không theo dõi tiến trình.',
    'ship.summary_len': 'Báo cáo ngắn không vượt giới hạn ký tự của project (mặc định 1500).',
    'ship.checked': 'Phải liệt kê những điều agent đã tự chạy, tự nhìn.',
    'ship.unverified': 'Không giao kèm danh sách "chưa kiểm chứng": việc dở thì làm cho xong hoặc hỏi user ngay trong phiên.',
    'ship.open': 'Báo cáo ngắn không được chứa việc còn mở ("chưa kiểm", "cần anh quyết"…).',
    'ship.report_rules': 'Biên bản nghiệm thu tối đa 330 chữ nhìn thấy ngay, chỉ ghi thứ đã xong, số đo nào cũng đủ bản cũ và bản mới, và biên bản phát hành có đủ các số đo project bắt buộc (ví dụ GPU lúc chat đang làm việc).',
    'ship.one_report': 'Giao lại sau góp ý phải giao đúng biên bản của lần giao trước, không đổi sang biên bản khác.',
    'ship.knowledge': 'Giao hàng phải kèm ít nhất một kiến thức rút ra từ việc này (kiến trúc, lệnh chạy, số đo, điều user chốt), hoặc ghi rõ vì sao việc này không có kiến thức mới.',
    'ship.lesson': 'Giao lại sau góp ý của user phải kèm bài học rút ra (sai lầm hoặc kiến thức mới, hoặc gộp vào bài cũ), hoặc ghi rõ vì sao góp ý đó không có bài học.',
    'ship.report_built': 'Biên bản nghiệm thu phải được dựng lại sau lần sửa nội dung cuối cùng.',
    'ship.media': 'Ảnh / video gửi kèm phải là file có thật, đường dẫn tuyệt đối.',
    'ship.gates_green': 'Mọi chốt phải đang qua được ví dụ kiểm của chính nó.',
    'ship.stale_reports': 'Giao hàng khi sổ còn ghi sai trạng thái của biên bản khác thì bị từ chối: đưa sổ về đúng thực tế trước.',
    'ship.trash': 'Đồ thử không thuộc loại "giữ cho user xem" phải dọn xong trước khi giao.',
    'complete.qc': 'Chưa đủ mọi làn kiểm nặng đạt thì chưa đóng việc.',
    'complete.no_qc': 'Đóng việc không qua kiểm nặng chỉ cho việc không phát hành sản phẩm, và phải ghi lý do.',
    'complete.report': 'Biên bản nghiệm thu bản cuối phải đã dựng.',
    'complete.trash': 'Mọi đồ thử, kể cả thứ giữ cho user xem, phải dọn xong.',
    'learn.event': 'Bài học phải có ít nhất một câu trọn nghĩa, đọc riêng vẫn hiểu.',
    'learn.duplicate': 'Bài học giống bài đã có thì phải gộp vào bài cũ, hoặc nói rõ khác ở đâu. Không ghi trùng.',
    'learn.same_kind': 'Chỉ gộp hai bài cùng loại (kiến thức với kiến thức, sai lầm với sai lầm).',
    'learn.two_forms': 'Sai lầm phải có cả bài học bằng chữ lẫn chốt tự động, hoặc lý do vì sao máy không kiểm được.',
    'learn.gate_proof': 'Chốt mới phải tự chứng minh: có ví dụ phải chặn và ví dụ phải cho qua, và qua được cả hai.',
    'story.plain': 'Kể bằng ba câu lời thường (đang làm gì → chuyện gì xảy ra → kết quả), không mã nội bộ, tên file hay thuật ngữ.',
    'story.gate_fixed': 'Muốn ghi một lần chặn là "chặn nhầm" thì phải sửa chốt cho xanh trước.',
    'qc.lane': 'Kết quả kiểm chỉ ghi cho đúng các làn của dự án.',
    'qc.evidence': 'Ghi "đạt" phải kèm bằng chứng mà agent đã tự mở ra đọc lại.',
}

USE_RE = re.compile(r"checks\.say\(\s*'([a-z_.]+)'")


def say(cid, text):
    """Câu từ chối của chốt `cid`. Chốt chưa đăng ký ở CHECKS thì không được dùng — trang liệt kê chốt sẽ thiếu nó."""
    if cid not in CHECKS:
        raise KeyError(f'chốt chưa đăng ký ở lib/checks.py: {cid}')
    return text


def used():
    """id → số chỗ trong mã nguồn engine gọi say() với id đó."""
    out = {}
    for p in [pool.ENGINE / 'solid.py', *sorted((pool.ENGINE / 'lib').glob('*.py'))]:
        if p.name == 'checks.py':
            continue
        for cid in USE_RE.findall(p.read_text()):
            out[cid] = out.get(cid, 0) + 1
    return out


def selftest():
    """Sổ đăng ký phải khớp mã nguồn: trả list lỗi (rỗng = khớp)."""
    u = used()
    errs = [f'chốt `{c}` được dùng trong mã nhưng chưa đăng ký ở lib/checks.py' for c in sorted(set(u) - set(CHECKS))]
    errs += [f'chốt `{c}` có trong lib/checks.py nhưng không còn chỗ nào trong mã dùng — xoá khỏi sổ hoặc nối lại' for c in sorted(set(CHECKS) - set(u))]
    errs += [f'chốt `{c}`: tiền tố lạ (không có trong WHEN)' for c in CHECKS if c.split('.')[0] not in WHEN]
    return errs


def by_moment():
    """[(lúc chạy, [(id, câu lời thường)])] theo thứ tự WHEN."""
    return [(label, [(c, t) for c, t in CHECKS.items() if c.split('.')[0] == k]) for k, label in WHEN.items()]
