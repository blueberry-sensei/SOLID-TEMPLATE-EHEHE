# SOLID — bộ khuôn workflow cho agent

"Ship nhanh để user nghiệm thu; review nặng và QC chỉ khi sắp release."

- `solid.py` — CLI (`python3 .solid/solid.py --help`), chỉ dùng thư viện chuẩn của Python 3.10+.
- `lib/pool.py` workbench pool + workbench mini theo phiên · `lib/brain.py` kho kiến thức định dạng sổ tay (entry + sự kiện) + embedding cục bộ ·
  `lib/gates.py` cổng sai lầm gắn hook · `lib/show.py` chốt cho xem sớm (user được nhìn lúc agent còn làm) · `lib/hooks.py` hook của Claude Code · `lib/report.py` biên bản nghiệm thu + sổ index.
- `template/` — luật lõi (`AGENTS.core.md`), hook (`hooks.json`), cấu hình mẫu, cổng mẫu, design system của biên bản (`report/`).

- `book-server.py` — service nhỏ (127.0.0.1:2027) cho nút "OK rồi, đóng việc này" trên biên bản: user bấm là việc thành COMPLETED, bỏ QC.
  Từ chối request đến từ tiến trình trong sandbox bwrap (agent bị nhốt, trình duyệt agent điều khiển). Chạy nền, ví dụ systemd user:
  `ExecStart=/usr/bin/python3 <project>/.solid/book-server.py`, `Restart=on-failure`.
- `codex/` — hook cho Codex: `dispatch.py` (tìm `.solid` của project theo `cwd` của phiên) + `requirements.toml` (managed, cài một lần cho cả máy,
  hướng dẫn ở đầu file). Một máy nhiều project dùng chung một bản cài.
- `template/agents/` — sub-agent QC mẫu `qc-code`, `qc-e2e` (context sạch); `init` chép vào `.claude/agents/` và `.codex/agents/`.

Cài sang project khác: `python3 .solid/solid.py init <thư mục project>` rồi làm theo các bước nó in ra.
Dữ liệu của project nằm ở `<project>/workbench-pool/`; thư mục này không chứa gì riêng của một project.
Cần: `bwrap` nếu dùng hộp kín QC; một model embedding kiểu OpenAI `/v1/embeddings` (mặc định bge-m3 ở `127.0.0.1:2019`) — tắt thì tra bằng từ khoá.
