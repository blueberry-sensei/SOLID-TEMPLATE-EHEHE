# SOLID — workflow cho agent lập trình: ship nhanh để nghiệm thu, QC nặng khi đã ưng

> Dùng cho Claude Code, Codex, AGY (Antigravity CLI) và agent bất kỳ. Engine kèm theo ở `3-qua-tang/`, biên bản mẫu ở `2-bien-ban-mau/`.

## 1. Ý tưởng trong 30 giây

Agent mạnh viết code rất nhanh, nhưng người giao việc thường phải chờ rất lâu mới được nhìn, và agent hay quên luật, quên điều đã chốt,
lặp lại lỗi cũ. SOLID giải quyết bằng **máy gác thay vì trí nhớ**:

- **Ship nhanh để user nghiệm thu**; review nặng + QC 5 làn chỉ chạy **sau khi user đã ưng**.
- Chính agent mạnh đang dùng tự code, tự review, tự chạy E2E — không giao model rẻ, không dùng sub-agent để code.
- Mọi luật quan trọng có **hook** canh: quên cũng bị chặn. Mỗi sai lầm thành một **cổng** chặn đúng lệnh đó lần sau.
- Mỗi việc để lại **bài học** trong một kho chung cho mọi phiên, mọi CLI.

## 2. Vòng làm việc

```
phiên mới → WORKBENCH (mới, hoặc nối việc dở của CLI khác) → goal set + RECALL kho bài học → LÀM RÕ (≤ 3 câu, kèm đề xuất)
  → TỰ LÀM: code ⇄ tự review theo 5 tiêu chí ⇄ build / lint / test ⇄ E2E thật đúng vai, mọi cỡ màn   ── cho xem sớm ──► user nhìn
  → BIÊN BẢN + SHIP ──► user xem
       ├─ góp ý  → sửa tiếp (giao lại phải kèm bài học từ lần góp ý)
       ├─ bấm "OK rồi" trên biên bản → xong luôn, bỏ QC
       └─ ưng    → QC 5 làn song song (mỗi làn một sub-agent context sạch) → có lỗi: chờ ĐỦ 5 làn, sửa MỘT thể → xong + dọn rác
```

| Trạng thái việc | Nghĩa | Agent được dừng lượt? |
| --- | --- | --- |
| `IN_PROCESS` | đang làm | Không (chờ việc nền / chờ user trả lời: `solid wait "lý do"`) |
| `USER_REVIEWING` | đã ship, chờ user | Có |
| `QC_VALIDATION` | user đã ưng, đang QC | Chỉ khi QC đang chạy nền |
| `BLOCKED` | cần user quyết đúng một điều | Có |
| `COMPLETED` | xong, đã dọn rác | Có |

**Cho xem sớm (máy gác):** có thứ chạy được là chụp ảnh / quay rồi `solid show "<user dùng thử được gì>" --media <ảnh>`. Làm quá 90 phút
(chỉnh được) mà user chưa được nhìn gì → hook từ chối sửa code sản phẩm cho tới khi cho xem.

## 3. Workbench — mỗi phiên một bàn làm việc

- **Pool** `workbench-pool/` của cả project, mọi phiên và mọi CLI dùng chung: `knowledge/`, `mistakes/` (+ `gates/`), `reports/`, `project/`.
- **Workbench mini** `workbench-pool/sessions/<ngày>-<id>/` của một phiên: `goal.json` (yêu cầu nguyên văn, trạng thái), `recall.md` (bài học đã nạp),
  `log.md` (nhật ký mốc), `prompts.jsonl` (mọi lời user nguyên văn), `trash.json` (sổ đồ thử), `qc.json`, `events.jsonl` (sổ sự kiện).
- **Đổi CLI giữa chừng** (Codex hôm qua, Claude hôm nay): `solid session list` → `solid session resume <workbench>`. Phiên mới hiện lại đủ
  yêu cầu nguyên văn, nhật ký, bài học — không đoán tiến độ từ trí nhớ.

## 4. Kho bài học (knowledge pool)

Mỗi bài là một file markdown ngắn; file là nguồn sự thật, chỉ mục chỉ là thứ dựng lại được.

```
## K-0012 · [2026-11-14] Giá trong giỏ hàng tính ở một chỗ duy nhất · #giỏ-hàng #giá
- **Trạng thái:** ACTIVE
- **Sự kiện:**
  - Hàm `cartTotal()` trong `cart/price.js` là nơi duy nhất áp khuyến mãi; trang giỏ hàng và trang thanh toán đều gọi nó.
  - Khuyến mãi theo combo áp trước, mã giảm giá áp sau.
```

- **Hai loại:** kiến thức `K-` (sự thật bền: kiến trúc, lệnh chạy, số đo, điều user chốt) và sai lầm `M-` (làm sai / giả định sai / bị sửa lưng:
  bối cảnh · đã làm sai · gốc rễ · LUẬT · sự kiện).
- **Tra (recall):** ngay sau khi mở việc, 2–5 câu hỏi ngắn mỗi câu một góc (việc sắp làm · module / triệu chứng · thứ nguy hiểm sắp đụng). Tìm theo
  nghĩa bằng bge-m3 chạy trên máy; tắt model thì lùi về từ khoá và phải nói rõ là có thể sót. Kết quả ghi vào workbench và **in lại mỗi lần mở phiên
  / sau khi nén hội thoại**.
- **Ghi (một cửa, chống trùng):** engine so với kho; giống bài cũ ≥ 0,70 thì dừng, bắt chọn `--fuse <ID>` (gộp) hoặc `--distinct "khác ở chỗ nào"`.
- **Kho lớn theo việc:** ship bị chặn nếu việc chưa để lại ít nhất một kiến thức; giao lại sau góp ý bị chặn nếu chưa có bài học từ lần góp ý đó.
- Không xoá bài; hết đúng thì đổi trạng thái `SUPERSEDED` / `RESOLVED`.

## 5. Cổng sai lầm (mistake gate)

Sai lầm tồn tại ở hai dạng: chữ (để agent chủ động né) và **cổng** — một bài test gắn vào hook trước mỗi công cụ, quên luật vẫn bị chặn.

```json
{ "id": "M-0007",
  "plain": "Agent không xoá dữ liệu trên sổ đơn hàng thật.",
  "rules": [ { "tool": "Bash", "field": "command",
               "pattern": "{CMD}psql\\b[^\\n]*\\borders_prod\\b[^\\n]*\\b(delete|drop|truncate)\\b",
               "message": "lệnh xoá trên sổ đơn hàng thật — thử trên bản sao (xem M-0007)" } ],
  "tests": [ { "tool": "Bash", "input": { "command": "psql orders_prod -c 'delete from orders'" }, "expect": "block" },
             { "tool": "Bash", "input": { "command": "psql orders_copy -c 'delete from orders'" }, "expect": "allow" } ] }
```

- `field`: `command` · `path` · `text` (nội dung sắp ghi) · `any`. `{CMD}` = chỗ một lệnh được GỌI — lệnh chỉ nhắc tên trong chú thích / grep không bị chặn.
- Mỗi cổng bắt buộc có ca `block` và ca `allow`; `solid gate test` phải xanh. Cần logic vượt regex: trỏ tới file Python có hàm `check(...)`.
- **Agent mắc lỗi thì TỰ viết cổng mới hoặc sửa cổng cũ, không cần xin phép, nhưng phải báo lại user một dòng** (từ giờ máy chặn chuyện gì).
- Cổng chặn oan: sửa cổng + thêm ca thử, ghi `solid gate oan` (ba câu lời thường). Không lách bằng cách đổi cách viết lệnh.

## 6. Runtime — bốn hook, ba CLI

| Hook | Làm gì |
| --- | --- |
| Mở phiên | dựng / nạp workbench, in vào hội thoại; **sau khi nén hội thoại: in lại workbench + bật cờ "phải đọc lại"** |
| Mỗi lời user | chép nguyên văn; in một dòng trạng thái việc + bước kế + đồng hồ cho xem sớm |
| Trước mỗi công cụ | còn cờ "phải đọc lại" → chặn MỌI công cụ trừ `solid reread`; chạy mọi cổng; sửa code sản phẩm khi chưa mở việc / chưa tra bài học / quá hạn cho xem → từ chối |
| Agent định dừng | chưa đọc lại sau nén → không cho dừng; việc còn dở / còn đồ thử / QC chưa đủ → bắt làm tiếp, nhả sau 2 lần chặn liên tiếp |

| CLI | Cách gắn | Lưu ý đã đo thật |
| --- | --- | --- |
| **Claude Code** | `.claude/settings.json` (init tự gắn) | đủ 4 hook, có sự kiện nén (`SessionStart` source `compact`) |
| **Codex** | `.codex/hooks.json` (định dạng giống Claude) + `[features] hooks = true` | khai hook bằng TOML trong `config.toml` của project thì Codex KHÔNG chạy; user phải bấm **Trust** cho hooks một lần (chưa trust: bỏ qua im lặng). Sau nén Codex gửi lại `SessionStart` → cơ chế đọc lại chạy. Sửa file qua `apply_patch` cũng qua cổng |
| **AGY** | plugin `.agents/plugins/solid/` (hook + sub-agent) | thư mục project phải nằm trong `trustedWorkspaces`; chỉ có 6 sự kiện (`SessionStart`, `PreInvocation`, `PostInvocation`, `PreToolUse`, `PostToolUse`, `Stop`) — **không có sự kiện nén**: luật bắt agent tự `solid reread` khi thấy mất mạch. Hook tự chèn `--session` vào lệnh `solid` |

Hook lỗi không bao giờ được làm sập phiên: ghi lỗi ra file, thoát mã 0. (Bài học đắt giá: hook thoát mã 2 vì sai tham số → Claude Code coi là "không
cho dừng" → phiên lặp vô hạn, đốt sạch hạn mức. Engine kèm theo đã chặn điều này.)

## 7. Sống sót sau auto-compact

Khi hội thoại dài, CLI tự nén (auto-compact): lịch sử bị thay bằng một bản tóm tắt **do chính agent viết**. Lỗi điển hình sau đó: agent tin bản
tóm tắt ("đã release" — thật ra chưa push), quên điều user đã chốt, hỏi lại chuyện đã quyết, làm sai yêu cầu mới nhất. SOLID coi bản tóm tắt
**không phải nguồn sự thật** và ép agent đọc lại sự thật từ đĩa:

```
user chat ──► AUTO COMPACT ──► hook "mở phiên" (source = compact)
                                 ├─ ÉP workbench quay lại hội thoại: việc đang làm, yêu cầu nguyên văn MỚI NHẤT TRƯỚC, nhật ký, bài học đã nạp
                                 └─ bật cờ "phải đọc lại"
                                         │
                hook "trước mỗi công cụ" ─┤  còn cờ → CHẶN MỌI công cụ (kể cả đọc file), chỉ cho chạy `solid reread`
                hook "định dừng"         ─┤  còn cờ → KHÔNG cho dừng, không nhả
                                         ▼
                `solid reread` in lần lượt từng phần, không cắt chữ:
                  1. trạng thái phát hành đọc thẳng từ git (bản đã phát hành, commit chưa push…) — nếu project khai `release`
                  2. việc đang làm: tên, trạng thái, lần ship gần nhất, danh sách yêu cầu
                  3. TOÀN BỘ lời user nguyên văn của phiên, mới nhất trước
                  4. toàn bộ nhật ký phiên (`solid log`), mới nhất trước
                  5. bài học đã nạp + sổ đồ thử đang mở
                in xong phần cuối → gỡ cờ → làm tiếp đúng việc
```

- **Vì sao chặn cả việc đọc file:** nếu chỉ "nhắc", agent bận việc sẽ bỏ qua. Khoá cứng là cách duy nhất chắc chắn nó đọc lại trước khi hành động.
- **Agent giúp mình sống sót:** ghi `solid log "<mốc + bước kế>"` ở mỗi mốc. Nhật ký này là thứ duy nhất nói "đã làm tới đâu" sau khi nén.
- **Điều user đã chốt thì làm theo, không hỏi lại:** chúng nằm trong lời nguyên văn được in lại.

| CLI | Có tự kích hoạt không | Đã kiểm thế nào |
| --- | --- | --- |
| **Claude Code** | Có — `SessionStart` với `source: compact` | giả lập đủ 7 bước: in lại workbench, chặn mọi công cụ, chặn dừng, chỉ cho `reread`, đọc xong thì mở lại |
| **Codex** | Có — sau khi nén Codex gửi lại `SessionStart` (không cần hook `PostCompact`) | chạy thật với ngưỡng nén ép thấp (`codex exec -c model_auto_compact_token_limit=6000`): sau mỗi lần "context compacted", agent bị ép chạy `reread`, dừng bị chặn |
| **AGY** | **Không** — plugin AGY chỉ có 6 sự kiện, không có sự kiện nén | luật bằng chữ: thấy mất mạch (không nhớ yêu cầu, không chắc đã làm tới đâu) thì tự chạy `solid reread`. Có thể ép AGY nén sớm để thử bằng biến `AGY_CLI_AUTO_COMPACT_OVERRIDE` (vd `80K`) |
| **CLI không có hook** | Không | agent tự chạy `solid --session <id> reread` khi mất mạch |

## 8. Ship và biên bản (spec của việc)

- **Ship = giao thứ đã xong**: bản chạy thử mở sẵn (cách ly dữ liệu thật) + ảnh / video + báo cáo ngắn + biên bản. Điều chưa kiểm được hay cần user
  quyết thì hỏi TRƯỚC khi ship; lệnh ship từ chối báo cáo còn "chưa kiểm", "cần anh quyết"…
- **Báo cáo ngắn:** giới hạn ký tự trong config (`summary_max`, gợi ý 400). Viết cho người không theo dõi: chuyện gì → ảnh hưởng gì → đã làm gì.
- **Biên bản** (`report.json` → HTML tĩnh): máy đếm ≤ 330 chữ nhìn thấy ngay, ≤ 450 chữ sau cú bấm. Mỗi yêu cầu một thẻ: lời user → thứ nhận được →
  trước / giờ → ảnh. Số đo cũ / mới bằng số đo thật. Sau một cú bấm: cách làm, vì sao chọn cách này, điều đã tự kiểm. Xem mẫu ở `2-bien-ban-mau/`.
- **Một việc, một biên bản:** góp ý thì sửa tiếp đúng biên bản đó. Nút **"OK rồi"** trên biên bản: user ưng tới mức bỏ QC thì bấm là xong
  (service chỉ nhận click từ trình duyệt của người, từ chối request do agent gửi).

## 9. QC 5 làn — chỉ sau khi user ưng

| Làn | Tìm lý do để KHÔNG phát hành |
| --- | --- |
| `convention` | convention + design system, code bẩn, hardcode, mẹo lách cho xong, tạo mới thứ đã có, over-engineering, yêu cầu bị sót |
| `performance` | memory leak, tài nguyên (query, N+1, CPU, RAM, mạng), FPS, số lần re-render từng component / màn — bằng số đo |
| `security` | **Access Matrix trước nhất** (vai × chức năng × hành động, kể cả gọi API thẳng), lộ credential, lỗ hổng tấn công |
| `compat` | user cũ, dữ liệu cũ, vận hành cũ, contract API cũ; tải 500 người dùng đồng thời; chạy lại toàn bộ danh mục hồi quy |
| `uiux` | dùng như người thường ở desktop / tablet / mobile / mobile nhỏ: shadow bị cắt, lệch padding, giật, dropdown bị che / tràn, animation thô |

- **Context sạch:** `solid qc brief <làn>` in đúng đầu vào: lời user nguyên văn + phạm vi diff + môi trường chạy thử. Không kèm lời giải thích hay
  kết luận PASS của agent code (người kiểm đọc lời biện hộ thì kiểm theo lời biện hộ). QC chỉ đọc và báo, không sửa code.
- **Model:** Claude Code → Sonnet bản mới nhất, effort high (khai trong frontmatter). Codex → agent mới `fork_turns: "none"`, không truyền model /
  effort (kế thừa phiên chính). AGY → sub-agent của plugin, không khai model (kế thừa).
- **5 làn song song, chờ đủ** rồi mới sửa MỘT thể; cấm vòng "một làn về → sửa → chạy lại làn đó". Lỗi lọt ra bản phát hành = thêm mục hồi quy
  phải FAIL trên bản lỗi. Prompt các làn có một nguồn (`.claude/agents/qc-*.md`); `solid agents` sinh lại bản Codex và AGY.

## 10. Luật chung nên giữ

- Root cause only — cấm workaround, fallback che lỗi, nuốt lỗi. Evidence only — chỉ báo "xong" cho thứ đã chạy và có bằng chứng.
- Đồ thử (dữ liệu test, bản dev, tiến trình nền) ghi sổ ngay lúc tạo; còn mục chưa dọn thì không ship / không hoàn tất được.
- Hành động khó đảo ngược hoặc hướng ra ngoài (xoá dữ liệu thật, deploy, gửi tin ra ngoài) chỉ khi user yêu cầu rõ.
- **Không tự đánh thức / chạy ngầm phiên agent khác** (resume + chạy một mình): phiên lặp không ai nhìn có thể đốt hết tiền. Sub-agent gọi bằng
  công cụ của CLI thì vẫn được.
- Báo cáo cho user cực ngắn, bằng ngôn ngữ tính năng; chi tiết để trong biên bản.

## 11. Lệnh hay dùng

| Lệnh (`solid` = `py -3 -X utf8 .solid/solid.py` trên Windows, `python3 .solid/solid.py` nơi khác) | Để làm gì |
| --- | --- |
| `solid goal set "<tên>" --request "<nguyên văn>"` · `solid recall "<việc>" "<module>"` | mở việc + nạp bài học |
| `solid show "<câu>" --media <ảnh>` · `solid log "<mốc>"` | cho xem sớm · ghi mốc sống sót qua nén |
| `solid know add …` · `solid mistake add … --gate <file.json>` · `solid gate test` | ghi kiến thức · ghi sai lầm + cổng · kiểm cổng |
| `solid report new <slug>` · `solid report build` · `solid goal ship …` | biên bản + giao |
| `solid goal feedback "<nguyên văn>"` · `solid goal approve` · `solid qc brief <làn>` · `solid qc record …` · `solid goal complete` | vòng góp ý + QC |
| `solid session list` · `solid session resume <workbench>` · `solid reread` · `solid doctor` | đổi CLI · đọc lại sau nén · tự kiểm |
