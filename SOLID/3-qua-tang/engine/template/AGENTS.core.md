# AGENTS.md — {{project}} · workflow SOLID

Luật cho mọi agent (Claude Code, Codex, AGY, agent khác) làm việc trong thư mục này. Đọc hết trước dòng code đầu tiên.
File này **sinh ra** từ `.solid/template/AGENTS.core.md` + `workbench-pool/project/PROJECT.md` bằng `solid wire`; sửa nguồn, không sửa file này.

**Triết lý: ship nhanh để user nghiệm thu; review nặng và QC chỉ khi user đã ưng.** Hai thứ được ưu tiên trên hết:
chất lượng code tổng thể (chính agent mạnh mà user đang dùng tự code và tự soát, không giao model rẻ code) và tốc độ đưa
thành phẩm tới mắt user (user không phải chờ QC xong mới được dùng thử).

`solid` trong file này = `{{cli}}` chạy từ thư mục gốc. `solid --help` liệt kê đủ lệnh.

## 1. Vòng làm việc

```
phiên mới → WORKBENCH (mới, hoặc nối workbench cũ của CLI khác) → goal set + RECALL kho bài học → LÀM RÕ + thảo luận với user
   → TỰ LÀM (code ⇄ tự review ⇄ test ⇄ E2E thật; không sub-agent) ── cho xem sớm (solid show) ──► user nhìn
   → BIÊN BẢN theo template SOLID → SHIP ──► user xem
        ▲                                   │
        └── feedback (goal feedback; giao lại phải kèm bài học) ◄──┤
                     user bấm "OK rồi" trên biên bản → COMPLETED luôn, bỏ QC ◄──┤
                                                              user ưng (goal approve)
        ┌── có issue: chờ ĐỦ 5 làn, sửa MỘT thể, tự kiểm lại (goal qc-fail) ◄──┐    ▼
        └──────────────────────────────────────────────► QC 5 làn song song, mỗi làn một sub-agent context sạch
                                                                     │ mọi làn PASS
                                                                     ▼
                                               goal complete → biên bản bản cuối + dọn rác
```

| Trạng thái GOAL | Nghĩa | Được dừng lượt? |
| --- | --- | --- |
| `IN_PROCESS` | đang làm | Không. Làm tiếp tới khi ship được (chờ việc nền / chờ user trả lời câu làm rõ: `solid wait "lý do"`) |
| `USER_REVIEWING` | đã ship, chờ user | Có |
| `QC_VALIDATION` | user đã ưng, đang QC | Chỉ khi QC đang chạy nền (`solid wait`) |
| `BLOCKED` | cần user quyết một điều | Có |
| `COMPLETED` | xong, đã dọn rác | Có |

1. **Workbench.** Mỗi phiên một workbench mini (hook tự dựng với Claude Code / Codex). Việc đang dở từ phiên trước, kể cả phiên của
   CLI khác (Codex hôm qua, Claude hôm nay): `solid session list` → `solid session resume <workbench>`; workbench hiện lại đủ yêu cầu nguyên
   văn, nhật ký, bài học đã nạp. Không đoán tiến độ từ trí nhớ.
2. **Goal + recall.** `solid goal set "<tên>" --request "<lời user NGUYÊN VĂN>"` (mỗi ý một `--request`; ảnh user gửi thì mở ra xem và ghi
   họ chỉ vào cái gì), rồi `solid recall "<mô tả việc>" "<module / triệu chứng>" "<thứ nguy hiểm sắp đụng>"`. Mở đủ file bài học được
   trả về, kiểm thứ nó nhắc tới còn tồn tại. Hook chặn sửa code sản phẩm khi thiếu hai bước này.
3. **Làm rõ và thảo luận.** HỎI khi: hai cách hiểu cho ra hai sản phẩm khác nhau; việc khó đảo ngược, tốn tiền, đụng dữ liệu thật; thiếu thứ
   không tự tìm được (tài khoản, quyết định sản phẩm). TỰ HIỂU khi: code hoặc kho bài học trả lời được; chi tiết nằm trong phạm vi đã giao;
   có mặc định hợp lý. Gom câu hỏi một lần, tối đa 3 câu, kèm đề xuất của mình. Điều user chốt: `solid goal set --add --clarified "…"`.
   User vắng (đi ngủ, bảo tự xử lý): chọn mặc định an toàn nhất và ghi "đã tự chọn X vì Y" vào báo cáo; không ngồi chờ.
4. **Tự làm, tự review tới E2E — không dùng sub-agent để code hay review thay mình.** Lặp: code → đọc lại toàn bộ diff của chính mình theo đủ
   5 tiêu chí QC ở mục 5 → gate máy (build, lint, test) → chạy thật E2E trên bản local, đúng vai người dùng thật, ở mọi cỡ màn → sửa.
   Với mỗi yêu cầu, tự hỏi "user sẽ làm gì tiếp": mọi đường vào, mọi đường thoát, làm lại lần hai, màn nhỏ, mất mạng, tính năng lân cận
   dùng chung code. Ghi `solid log "…"` ở mỗi mốc để sống sót qua auto-compact.
   **Cho xem sớm — máy gác.** Có thứ chạy được là cho xem ngay: chụp ảnh / quay thứ đang chạy rồi
   `solid show "<một câu: user dùng thử được gì>" --media <đường dẫn tuyệt đối> [--req U…] [--dev-port <cổng> | --no-dev "vì sao"]` và nói đúng
   câu đó với user. Không phải ship: không cần xong hết, không cần biên bản. Quá hạn (`show.every_min`, mặc định 90 phút làm việc) chưa cho
   xem thì hook từ chối sửa code sản phẩm.
5. **Biên bản + ship** (mục 4). Không chạy QC ở bước này.
6. **User phản hồi.** Feedback → `solid goal feedback "<nguyên văn>"` và quay lại bước 3; ship lại bị chặn tới khi phiên ghi bài học từ lần góp ý
   đó (`mistake add` / `know add`, hoặc gộp vào bài cũ; thật sự không có bài học thì `--no-lesson "vì sao"`). Ưng ý → `solid goal approve`.
   User cũng có thể bấm **"OK rồi, đóng việc này"** trên trang biên bản: việc thành `COMPLETED`, không QC. Agent không tự bấm nút này.
7. **QC 5 làn** (mục 5) — chỉ sau `goal approve`. Rồi `solid goal complete`: gửi lại biên bản bản cuối.

## 2. Workbench

- **Pool** `workbench-pool/` là của cả project, mọi phiên và mọi CLI dùng chung: `knowledge/` (kiến thức), `mistakes/` (sai lầm + `gates/`),
  `reports/`, `project/` (phần riêng của project: luật, prompt các làn QC, file hồi quy, `flow.json`).
- **Workbench mini** `workbench-pool/sessions/<id>/` là của một phiên: `goal.json`, `recall.md`, `log.md`, `prompts.jsonl` (lời user
  nguyên văn), `trash.json` (sổ rác), `qc.json`, `events.jsonl`.
- **Theo CLI:**
  - *Claude Code:* hook trong `.claude/settings.json` tự dựng workbench, chép lời user, chặn theo chốt, giữ vòng lặp.
  - *Codex:* hook trong `.codex/hooks.json`; Codex chỉ chạy chúng sau khi user bấm "Trust" một lần (sửa file là phải duyệt lại). Id phiên từ
    `CODEX_SESSION_ID`; sửa file qua `apply_patch` cũng qua chốt. Thấy phiên Codex không in dòng `SOLID …` đầu lượt = hook chưa được trust: báo user.
  - *AGY:* plugin `.agents/plugins/solid/` (hook + sub-agent QC) tự nạp. Id phiên = id hội thoại của AGY; lệnh `solid` được hook tự kèm
    `--session`, agent không cần tự truyền. AGY không báo lúc hội thoại bị nén, nên khi thấy mất mạch (không nhớ yêu cầu, không chắc đã làm
    tới đâu) thì tự chạy `solid reread` trước khi làm tiếp.
  - *CLI chưa có hook:* đầu phiên `solid session new --cli <tên>` rồi MỌI lệnh kèm `solid --session <id> …`; đầu phiên chạy `brief`, mất mạch
    chạy `reread`; tự chạy `solid gate check --tool Bash --input '{"command":"…"}'` trước lệnh nguy hiểm.

## 3. Kiến thức và sai lầm

File markdown là chân lý; index embedding chỉ là thứ dẫn xuất. Entry viết theo định dạng sổ tay (entry + sự kiện): mỗi entry mang các **sự kiện** —
mệnh đề trọn nghĩa, đọc riêng vẫn hiểu, định danh để trong `backtick`.

- **Sau auto-compact: `solid reread` trước mọi việc khác** (hook chặn mọi công cụ và chặn dừng tới khi đọc xong phần cuối). Bản tóm tắt compact
  do chính agent viết, KHÔNG phải nguồn sự thật; điều user đã chốt thì làm theo, không hỏi lại.
- **Kiến thức** (sự thật bền: kiến trúc, lệnh chạy, số đo, điều user chốt): `solid know add --title … --event "…" --event "…"`.
  **Mỗi việc để lại kiến thức:** ship bị chặn tới khi phiên ghi ít nhất một `know add` từ lúc mở việc (hoặc `--no-knowledge "vì sao"`).
- **Sai lầm** (làm sai, giả định sai, bị user sửa lưng) tồn tại ở HAI dạng song song:
  1. văn bản — để agent chủ động né: `solid mistake add --title … --context … --wrong … --cause … --rule … --event …`
  2. **cổng** — bài test gắn vào hook PreToolUse, quên luật vẫn bị chặn: thêm `--gate <file.json>` (định dạng ở `.solid/lib/gates.py`).
     Cổng phải có ca thử `block` và `allow`; `solid gate test` phải xanh. Chỉ khi máy thật sự không kiểm được mới dùng `--no-gate "vì sao"`.
- Khi ghi, engine xếp hạng lại với kho. Giống một entry có sẵn → nó dừng và bắt chọn: `--fuse <ID>` (gộp) hoặc `--distinct "khác ở chỗ nào"`.
- Không xoá entry; hết đúng thì `solid status <ID> SUPERSEDED --by <ID mới>` hoặc `RESOLVED`.
- Cổng chặn một công cụ thì khớp ở **chỗ lệnh được gọi** (`{CMD}tên-công-cụ…`), không khớp mọi chỗ có tên nó.
- **Mắc lỗi thì TỰ viết cổng mới hoặc sửa cổng cũ — không cần xin phép, nhưng phải báo lại user** (một dòng lời thường trong tin nhắn kế tiếp:
  từ giờ máy chặn chuyện gì). Cổng vẫn phải có ca `block` + `allow` và `solid gate test` xanh trước khi coi là xong.
- Cổng chặn oan: sửa cổng và thêm ca thử, rồi `solid gate oan <ID> --doing "…" --happened "…" --result "…"`. Không lách cổng bằng cách đổi cách viết lệnh.
- Cổng nào cũng phải có `"plain"` (một câu lời thường cho user); câu từ chối mới trong engine đi qua `checks.say('<id>', …)` và đăng ký ở `lib/checks.py`.
- Model embedding tắt: recall chạy bằng từ khoá và phải nói rõ với user là có thể sót. Bật lại thì `solid reindex`.

## 4. Biên bản và ship: thứ user nhận được

**Ship = giao thứ ĐÃ XONG.** Chỉ ship thứ đã tự chạy và tự nhìn. Điều chưa kiểm được, hoặc điều cần user quyết, thì hỏi thẳng trong phiên TRƯỚC khi
ship — `solid goal block "<câu hỏi>"`. Báo cáo và biên bản không có mục "chưa kiểm chứng / nên biết / cần anh quyết" (lệnh ship soát và từ chối).
`solid goal ship --summary-file … --report <slug> --checked "…" [--media …] [--dev "…"]`.

1. **Bản dev mở sẵn** cho user dùng thử (cách ly với dữ liệu thật), kèm ảnh hoặc video; mỗi file một dòng, đường dẫn tuyệt đối.
2. **Báo cáo ngắn** (≤ `summary_max` ký tự trong config, mặc định 1500): user được gì, xem ở đâu. Viết cho người KHÔNG theo dõi tiến trình: chuyện gì → ảnh hưởng gì tới họ → đã làm gì;
   lời thường, không mã nội bộ, không kể mình đã vất vả thế nào.
3. **Biên bản nghiệm thu = spec của việc** (`solid report new|build`, template SOLID, xem từ `index.html` ở thư mục gốc): đọc hết trong ba phút — máy đếm:
   ≤ 330 chữ nhìn thấy ngay, ≤ 450 chữ sau các cú bấm. Nhìn thấy ngay: mỗi yêu cầu một thẻ (lời user → thứ họ nhận → trước / giờ → ảnh hoặc video)
   và số đo cũ / mới bằng **số đo thật**. Sau một cú bấm: cách làm, vì sao chọn cách này thay vì cách khác, điều đã tự kiểm.
   **Một việc, một biên bản:** vòng góp ý sau sửa tiếp đúng biên bản đã giao rồi build lại.
   Thẻ **flow đã làm gì** sinh tự động từ sổ sự kiện; agent chỉ thêm điều máy không tự biết bằng BA CÂU lời thường:
   `solid effect --doing "…" --happened "…" --result "…" [--ref <ID>]`.

## 5. QC 5 làn (chỉ sau khi user ưng)

| Làn | Sub-agent | Tìm lý do để KHÔNG phát hành |
| --- | --- | --- |
| `convention` | `qc-convention` | convention + design system của repo, code bẩn, hardcode, mẹo lách, trùng lặp thứ đã có, pattern tốt nhất, over-engineering, yêu cầu bị bỏ sót |
| `performance` | `qc-performance` | memory leak, tài nguyên (query, N+1, CPU, RAM, mạng), FPS, số lần re-render của từng component / màn |
| `security` | `qc-security` | lộ credential, lỗ hổng tấn công hệ thống hoặc người dùng, phân quyền theo vai — **Access Matrix là ưu tiên số một** |
| `compat` | `qc-compat` | lỗi cho user cũ, dữ liệu cũ, vận hành cũ, API/contract cũ; ở 500 CCU máy chủ có chịu nổi không |
| `uiux` | `qc-uiux` | dùng như người thường ở desktop / tablet / mobile / mobile nhỏ: shadow bị cắt, lệch / thiếu padding, giật, phần tử quá to, dropdown bị che / tràn, animation thô / lạm dụng / làm vỡ UI |

- Prompt của từng làn: nguồn duy nhất `.claude/agents/qc-<làn>.md`; sửa nguồn rồi `solid agents` sinh lại bản Codex (`.codex/agents/`) và AGY
  (`.agents/plugins/solid/agents/`). Không sửa tay hai bản sinh. File hồi quy và Access Matrix: xem phần riêng của project.
- **Model:** Claude Code → `qc-*` chạy **Claude Sonnet bản mới nhất, effort high** (đã khai trong frontmatter, không override khi spawn).
  Codex → spawn agent mới, `fork_turns: "none"`, KHÔNG truyền `model` / `reasoning_effort` (kế thừa đúng model + effort đang dùng).
  AGY → gọi sub-agent `qc-<làn>` của plugin (không khai model: kế thừa model + effort đang dùng).
- **Context sạch:** `solid qc brief <làn>` in đúng khối đầu vào: lời user nguyên văn + phạm vi diff (+ môi trường chạy thử). Đưa nguyên khối, không thêm
  tóm tắt, lời giải thích hay kết luận PASS của mình. Agent QC chỉ kiểm và báo, không sửa code.
- **5 làn chạy song song.** Chờ đủ mọi làn, tự mở lại report + ảnh của từng làn, ghi `solid qc record <làn> PASS|FAIL --evidence … [--issue …]`.
  Có issue → `solid goal qc-fail`, sửa hết một thể, tự kiểm lại happy case và các case xung quanh, rồi `solid goal approve --requeue`.
  Cấm vòng "một làn về → sửa → chạy lại làn đó".
- Lỗi lọt ra bản phát hành = thêm một mục vào file hồi quy, và mục đó phải FAIL trên bản lỗi. Feature mới thêm mục hồi quy cùng việc.
- Mọi làn PASS → `solid goal complete`.

## 6. Dọn rác

Thứ gì tạo ra để làm việc (dữ liệu test, bản dev, tiến trình nền, file scratch) thì ghi sổ ngay lúc tạo: `solid trash add "<cái gì, ở đâu>"`;
thứ cần giữ cho user xem tới khi goal xong: thêm `--keep complete`. Dọn xong: `solid trash done <id> --proof "<đã kiểm thế nào>"`.
Hook không cho ship / hoàn tất khi sổ còn mục chưa dọn. File scratch để trong `tmp/` (không rải ra thư mục gốc).

## 7. Luật chung

- **Root cause only.** Cấm workaround, fallback che lỗi, nuốt lỗi im lặng. Sửa gốc của điều user THẤY, không sửa theo nghĩa đen của prompt.
- **Evidence only.** Chỉ báo "xong" cho thứ đã chạy và có bằng chứng (output, ảnh, số đo).
- **Lỗi user báo** = thêm bước tự động bắt đúng lỗi đó và chứng minh bước đó từng FAIL trên bản lỗi.
- **Không cửa hậu cho test trong code sản phẩm.** Bản test phải thấy đúng thứ user thấy.
- **Viết như code xung quanh.** Cùng cách đặt tên, mật độ comment, idiom. Diff gọn, không refactor ngoài phạm vi. Đổi hành vi thì cập nhật tài liệu cùng lượt.
- **Hành động khó đảo ngược hoặc hướng ra ngoài** (xoá dữ liệu thật, chạm production, gửi tin ra ngoài, chạy test khi tài khoản thật đang nối):
  chỉ khi user yêu cầu rõ.
- **Giao tiếp:** tiếng Việt có dấu, câu ngắn, kết quả trước. Không ước tính số ngày. Báo cáo nói bằng ngôn ngữ tính năng (ai làm được gì mới), không
  dán mã entry, đường dẫn, tên hàm vào báo cáo cho user. Tin nhắn cuối phải tự đủ nghĩa: user chỉ đọc tin cuối.
