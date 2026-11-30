' Tự chạy icon khay SOLID Embedding (bge-m3 ở 127.0.0.1:2019) khi đăng nhập Windows.
Set sh = CreateObject("WScript.Shell")
base = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\SolidEmbed\"
sh.Run """" & base & "venv\Scripts\pythonw.exe"" """ & base & "embed_tray.pyw""", 0, False
