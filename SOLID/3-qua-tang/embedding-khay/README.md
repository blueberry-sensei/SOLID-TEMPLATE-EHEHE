# SOLID Embedding — máy chủ bge-m3 có icon khay (Windows)

Kho bài học của SOLID tìm theo NGHĨA bằng model embedding bge-m3 ở `127.0.0.1:2019` (API kiểu OpenAI `/v1/embeddings`).
Không có máy chủ thì vẫn chạy, nhưng lùi về tìm theo từ khoá (dễ sót). Một máy chủ dùng chung cho mọi project SOLID trên máy.

Icon chữ **E** trong khay: xanh = đang bật, xám = tắt, cam = đang khởi động. Bấm phải: Bật / Tắt / Kiểm tra / Mở log / Thoát.
Tự chạy cùng Windows. Máy chủ chết ngang thì icon tự chuyển xám (không báo bật giả).

## Cài (một lần cho cả máy)

```powershell
winget install --id Ollama.Ollama -e
# Ollama tự chạy app riêng ở cổng 11434 và tự thêm vào Startup — tắt đi để không chạy hai máy chủ:
Stop-Process -Name "ollama app","ollama" -Force
Move-Item "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup\Ollama.lnk" "$env:LOCALAPPDATA\Ollama.lnk.disabled"

$d = "$env:LOCALAPPDATA\SolidEmbed"; New-Item -ItemType Directory -Force $d
py -3 -m venv "$d\venv"; & "$d\venv\Scripts\python.exe" -m pip install pystray pillow
Copy-Item embed_tray.pyw $d
Copy-Item "SOLID Embedding.vbs" "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup\"
wscript "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup\SOLID Embedding.vbs"   # bật ngay

$env:OLLAMA_HOST = "127.0.0.1:2019"; ollama pull bge-m3                                      # ~1,2 GB, một lần
```

Kiểm: bấm phải icon → **Kiểm tra** (báo "1024 chiều"), hoặc trong project: `solid doctor` → `embedding: OK (1024 chiều)`.
Bật lại sau khi tắt lâu: `solid reindex` để nhúng các bài mới ghi lúc tìm theo từ khoá.

macOS / Linux: không cần app khay — chạy `OLLAMA_HOST=127.0.0.1:2019 ollama serve` bằng dịch vụ nền của hệ điều hành (launchd / systemd user).
