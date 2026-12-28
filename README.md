# Dam-san simulator

Dịch họp tiếng Nhật real-time và soạn câu trả lời.

Âm thanh loa máy (WASAPI loopback) → Whisper chạy trên máy (OpenVINO) → Claude → phụ đề.
Âm thanh không rời máy; chỉ văn bản được gửi tới Claude. Log nằm trong `logs/`.

## Cài đặt

Windows 10/11 64-bit, có mạng, trống khoảng 4 GB. Nhấp đúp **`Setup.cmd`**. Script cài uv, Python và thư
viện, Visual C++ Runtime, model Whisper, giọng tiếng Nhật (hỏi quyền quản trị), Claude Code, đăng nhập
Claude và tạo shortcut trên Desktop. Chạy lại được; phần đã có sẽ được bỏ qua. Mỗi người đăng nhập tài
khoản Claude của mình.

Cài thủ công:

```powershell
uv sync
uv run hf download OpenVINO/whisper-large-v3-turbo-int8-ov --local-dir models/whisper-large-v3-turbo-int8-ov
claude auth login          # cho backend "cli"; hoặc đặt ANTHROPIC_API_KEY và backend = "api"
copy meeting.example.md meeting.md
```

## Chạy

Nhấp đúp `Dam-san simulator.cmd` (sau khi đã cài đặt). Trong cửa sổ:

| Nút / phím | Việc |
|---|---|
| Bắt đầu / Dừng (F5) | Bật tắt nghe và dịch |
| Hồ sơ họp… | Sửa `meeting.md` |
| Lưu biên bản… | Xuất chữ Nhật và bản dịch ra `.txt` |
| Tiếng Nhật (F8) | Ẩn/hiện câu gốc |
| Gọn (F9) | Ẩn thanh công cụ |
| A− / A+ (Ctrl −/+) | Cỡ chữ |

Dòng lệnh:

```powershell
uv run python -m translator
uv run python -m translator --list-devices
uv run python -m translator --wav test.wav       # thử trên file ghi âm
uv run python -m translator --wav test.wav --asr-only
```

Cấu hình: `config.toml`.

## Trả lời bằng tiếng Nhật (F2)

Gõ ý bằng tiếng Việt hoặc Anh, **Tạo câu** (Ctrl+Enter): nhận phiên âm kiểu Việt, romaji, chữ Nhật và
nghĩa dịch ngược. **Gợi ý trả lời** đề xuất 3 câu theo nội dung đang họp. Các nút câu có sẵn dùng ngay.

**Nghe mẫu** (giọng nữ hoặc nam) cần giọng tiếng Nhật của Windows: Settings > Time & language >
Speech > Add voices > Japanese. Nghe mẫu qua tai nghe; muốn Teams nghe thấy thì cần thiết bị âm thanh ảo làm micro.

## Phụ đề Teams

Trong cuộc họp Teams: bấm **Captions**, đặt Spoken language là **Japanese**. Trong app, chọn Nguồn =
**Phụ đề Teams** rồi Bắt đầu. Teams nhận dạng và ghi tên người nói; app chỉ đọc chữ và dịch.
Khung phụ đề phải đang mở.

## Giới hạn

- Chỉ nghe âm thanh phát ra loa/tai nghe, không nghe micro của bạn.
- Cắt câu theo âm lượng: nhiều người nói chồng hoặc nhạc nền làm giảm chất lượng.
- Không phân biệt người nói.
- Câu được dịch sau khi người nói ngừng (hoặc sau tối đa `max_segment_s` giây).
