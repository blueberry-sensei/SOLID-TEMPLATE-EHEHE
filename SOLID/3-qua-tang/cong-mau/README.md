# Cổng mẫu — quà kèm SOLID

Mỗi cổng = một sai lầm có thật đã được "máy hoá": hook PreToolUse chặn đúng lệnh đó, kể cả khi agent quên luật. Nhập vào kho của project:

```
solid mistake add --title "<tiêu đề>" --context "…" --wrong "…" --cause "…" --rule "…" --event "…" --gate cong-mau/<tên>.json
```

rồi `solid gate test` (phải xanh). Sửa `pattern` cho hợp công cụ của project; chặn oan thì thêm ca `allow`, không lách bằng cách đổi cách viết lệnh.

## credential.json — Không đọc hay in file credential / khoá riêng

- **Bối cảnh:** Agent cần biết trạng thái đăng nhập của một CLI / dịch vụ.
- **Đã làm sai:** Mở file credential hoặc in output thô chứa token.
- **Gốc rễ:** Coi file credential như file cấu hình thường; transcript của agent được lưu và có thể bị chia sẻ.
- **Luật:** Không đọc, không in, không chép file credential / khoá riêng / .env. Cần trạng thái đăng nhập thì hỏi CLI có cấu trúc (vd `auth status`).

## agent-chay-ngam.json — Không tự đánh thức / chạy ngầm một phiên agent khác

- **Bối cảnh:** Một phiên agent hết hạn mức; agent khác muốn nó tự dậy làm tiếp.
- **Đã làm sai:** Đặt lịch resume phiên đó ở chế độ bỏ qua quyền, chạy một mình; hook lỗi giữ phiên lặp hàng trăm lần, đốt sạch hạn mức.
- **Gốc rễ:** Coi "tự dậy" là chạy nền không người trông; không ai nhìn thấy vòng lặp.
- **Luật:** Không tự đánh thức hay chạy nền phiên agent khác; để lại hướng dẫn và báo user tự mở phiên. Sub-agent gọi bằng công cụ của CLI thì vẫn được.

## deploy-tu-may-agent.json — Không deploy / phát hành thẳng từ máy agent

- **Bối cảnh:** Sửa xong, agent muốn đưa bản mới lên môi trường dùng chung cho nhanh.
- **Đã làm sai:** Chạy lệnh deploy / publish từ máy làm việc, đẩy code chưa được user nghiệm thu lên môi trường người khác đang dùng.
- **Gốc rễ:** Coi "xong code" là "được phát hành"; deploy là việc của user / pipeline.
- **Luật:** Agent không deploy, publish, push image hay phát hành app. Ship = giao bản chạy thử + biên bản; phát hành do user / CI làm.

## git-pha-huy.json — Không chạy lệnh git phá huỷ lịch sử / thay đổi của người khác

- **Bối cảnh:** Workspace đang có thay đổi dở của user hoặc của phiên khác.
- **Đã làm sai:** Chạy reset --hard / checkout -- / clean -fd / push --force để "dọn" cho sạch, xoá mất việc chưa commit của người khác.
- **Gốc rễ:** Coi workspace là của riêng mình; không kiểm thay đổi chưa commit thuộc về ai.
- **Luật:** Không reset --hard, checkout/restore để bỏ thay đổi, clean -fd, push --force, branch -D. Cần dọn thì báo user.
