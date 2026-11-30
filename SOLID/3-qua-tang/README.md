# Quà kèm SOLID — engine chạy được ngay

| Thư mục | Là gì |
| --- | --- |
| `engine/` | Engine SOLID 1.4.0 (Python 3.10+, chỉ thư viện chuẩn), đã chạy thật trên Windows, macOS / Linux. Hook cho Claude Code, Codex, AGY; 5 sub-agent QC; biên bản; nút "OK rồi". |
| `cong-mau/` | 4 cổng sai lầm có ca thử: đọc credential, tự chạy ngầm phiên agent khác, deploy từ máy agent, lệnh git phá huỷ. |
| `embedding-khay/` | Máy chủ bge-m3 dùng chung + icon khay bật / tắt (Windows). |

## Cài vào một project (5 phút)

```powershell
# Windows dùng "py -3 -X utf8"; macOS / Linux dùng "python3"
py -3 -X utf8 engine\solid.py init <thư mục project> --project "<Tên project>"
cd <thư mục project>
# 1. Sửa workbench-pool\project\PROJECT.md (luật riêng) rồi:
py -3 -X utf8 .solid\solid.py wire
# 2. Sửa workbench-pool\config.json: product_paths (code sản phẩm), repos (các repo git), qc_env (bản chạy thử + tài khoản test)
# 3. Nhập cổng mẫu (mỗi cổng một lệnh, xem cong-mau\README.md), rồi:
py -3 -X utf8 .solid\solid.py gate test
py -3 -X utf8 .solid\solid.py doctor
```

`init` tự dựng: `.solid/` (engine), `workbench-pool/` (kho + phiên + biên bản), `AGENTS.md` / `CLAUDE.md` / `GEMINI.md` (luật sinh ra),
hook Claude Code (`.claude/settings.json`), hook Codex (`.codex/hooks.json` + `config.toml`), plugin AGY (`.agents/plugins/solid/`),
5 sub-agent QC cho cả 3 CLI.

**Việc tay một lần mỗi project:**
- **Codex:** mở `codex` trong terminal ở thư mục project → chọn **Trust** cho project và cho hooks (chưa trust thì Codex bỏ qua hook, không báo).
- **AGY:** thêm thư mục project vào `trustedWorkspaces` trong `~/.gemini/antigravity-cli/settings.json` (AGY chỉ chạy hook của thư mục được tin).
- **Nút "OK rồi" trên biên bản** (tuỳ chọn): chạy nền `py -3 -X utf8 .solid\book-server.py` (cổng 2027).
