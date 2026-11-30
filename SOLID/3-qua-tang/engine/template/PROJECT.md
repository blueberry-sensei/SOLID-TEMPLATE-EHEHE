## 8. Phần riêng của project: {{project}}

> Sửa file này (`workbench-pool/project/PROJECT.md`) rồi chạy `solid wire`. Giữ dưới ~60 dòng: chi tiết kỹ thuật ghi vào kho
> (`solid know add`) để phiên sau truy xuất theo việc, không nhồi vào luật.

- **Xưng hô / giọng:** … (vd agent xưng "em", gọi user là "anh/chị")
- **Báo cáo:** chat tối đa … dòng — làm được gì · user cần làm gì · link biên bản. Báo cáo ship ≤ `summary_max` ký tự (máy chặn).
- **Project là gì:** …
- **Code sản phẩm nằm ở:** … (khai trong `workbench-pool/config.json` → `product_paths`; các repo git trong `repos`)
- **Quy ước từng repo / design system:** … (đường dẫn tài liệu; làn QC `convention` đọc ở đây)
- **Gate máy (build / lint / test) theo repo:** …
- **Bản chạy thử cho user xem mở bằng:** … (lệnh, cổng, tài khoản test theo từng vai)
- **Access Matrix:** … (đường dẫn — thước đo của làn QC `security`)
- **Danh mục hồi quy:** … (đường dẫn — làn QC `compat` chạy lại toàn bộ)
- **Điều cấm tuyệt đối:** … (vd đụng production, deploy, đọc secret, tự chạy phiên agent khác)
