# Dam-san simulator

Trợ lý họp tiếng Nhật trên Windows:

- **Nghe:** dịch real-time sang tiếng Việt hoặc tiếng Anh, hiện thành phụ đề.
- **Nói:** biến ý bạn gõ thành câu tiếng Nhật kèm phiên âm kiểu Việt, không cần biết tiếng Nhật.

![Đang dịch](docs/images/02-dang-dich.png)

## Mục lục

1. [Yêu cầu](#1-yêu-cầu)
2. [Cài đặt](#2-cài-đặt)
3. [Nghe và dịch](#3-nghe-và-dịch)
4. [Hồ sơ cuộc họp](#4-hồ-sơ-cuộc-họp)
5. [Họp qua Microsoft Teams](#5-họp-qua-microsoft-teams)
6. [Trả lời bằng tiếng Nhật](#6-trả-lời-bằng-tiếng-nhật)
7. [Cấu hình](#7-cấu-hình)
8. [Xử lý sự cố](#8-xử-lý-sự-cố)
9. [Dữ liệu đi đâu](#9-dữ-liệu-đi-đâu)
10. [Giới hạn](#10-giới-hạn)

## 1. Yêu cầu

- Windows 10 hoặc 11 bản 64-bit, có mạng, trống khoảng 4 GB.
- Tài khoản Claude của riêng bạn (gói trả phí hoặc API key).
- CPU đủ mạnh (từ 8 luồng) cho tinyasr. GPU Intel chỉ cần khi chọn `asr.engine = "whisper"`.
- Được công ty cho phép đưa nội dung họp vào Claude.

## Tự cập nhật

Mỗi lần mở, app kiểm tra nhánh `main` trên GitHub; có bản mới thì tải, cài rồi mở lại. Không có mạng thì
chạy bản đang có. `meeting.md`, biên bản, log và model được giữ nguyên. Nếu bạn đã sửa `config.toml`, file
của bạn được giữ và bản mặc định mới nằm ở `config.toml.new`. Thư mục clone bằng git chỉ được `git pull`
khi đang ở `main` và không có thay đổi. Tắt bằng `auto = false` trong mục `[update]` của `config.toml`.
Nhật ký: `logs/update.log`.

## 2. Cài đặt

1. Tải mã nguồn: trên GitHub bấm **Code → Download ZIP**, giải nén vào một thư mục cố định.
2. Nhấp đúp **`Setup.cmd`**. Nếu Windows cảnh báo file tải từ Internet, chọn **More info → Run anyway**.
3. Bấm **Yes** khi được hỏi quyền quản trị, và đăng nhập Claude trong trình duyệt khi được yêu cầu.
4. Chờ đến dòng `Cai dat xong`, rồi mở **Dam-san simulator** trên Desktop.

Script cài Visual C++ Runtime, uv, Python và thư viện, model Whisper (khoảng 1,6 GB), giọng tiếng Nhật của
Windows, Claude Code, file hồ sơ họp và shortcut. Chạy lại được, phần đã có sẽ được bỏ qua. Nếu dời thư
mục sau khi cài, chạy lại `Setup.cmd` để sửa shortcut.

<details>
<summary>Cài thủ công</summary>

```powershell
uv sync
uv run hf download OpenVINO/whisper-large-v3-turbo-int8-ov --local-dir models/whisper-large-v3-turbo-int8-ov
claude auth login          # hoặc đặt ANTHROPIC_API_KEY và backend = "api" trong config.toml
copy meeting.example.md meeting.md
uv run python -m translator
```

Giọng tiếng Nhật: Settings → Time & language → Speech → Add voices → Japanese.

</details>

## 3. Nghe và dịch

![Màn hình chính](docs/images/01-man-hinh-chinh.png)

1. Chờ thanh trạng thái báo **Sẵn sàng**.
2. **Dịch sang:** Tiếng Việt hoặc English.
3. **Nguồn:** thiết bị đang phát tiếng cuộc họp (loa hoặc tai nghe), hoặc **Phụ đề Teams**.
4. Bấm **Bắt đầu** (F5). Thanh **Âm thanh** ở góc dưới phải nhảy khi có người nói.
5. Bấm **Dừng** khi xong. Muốn đổi nguồn, ngôn ngữ hoặc hồ sơ họp thì dừng trước.

Mỗi câu gồm dòng tiếng Nhật (chữ xám) và bản dịch (chữ trắng). Câu dài hiện dần, bản dịch được cập nhật
khi người nói nói tiếp. Claude có thể sửa một câu trước đó nếu câu sau cho thấy đã hiểu sai (đánh dấu
`(đã sửa)`).

| Nút / phím | Việc |
|---|---|
| Bắt đầu / Dừng (F5) | Bật tắt nghe và dịch |
| Trả lời… (F2) | Mở khung soạn câu tiếng Nhật |
| Hồ sơ họp… | Nhập chủ đề, người tham dự, thuật ngữ |
| Lưu biên bản… | Xuất chữ Nhật và bản dịch ra `.txt` |
| Xóa màn hình | Xóa phụ đề đang hiện (log vẫn giữ) |
| Đăng nhập Claude | Khi báo chưa đăng nhập |
| A− / A+ (Ctrl −/+) | Cỡ chữ |
| Tiếng Nhật (F8) | Ẩn/hiện câu gốc |
| Bản nháp nhanh | Thêm bản dịch nháp bằng model nhỏ, tốn thêm hạn mức |
| Luôn ở trên, Độ mờ | Cách cửa sổ đè lên ứng dụng khác |
| Gọn (F9) | Ẩn thanh công cụ |

## 4. Hồ sơ cuộc họp

Đây là việc làm bản dịch chính xác hơn rõ nhất, nên điền trước mỗi buổi họp.

![Hồ sơ cuộc họp](docs/images/03-ho-so-hop.png)

- Chủ đề, người tham dự và vai trò giúp Claude hiểu ai đang làm gì.
- Mỗi dòng `- tiếng Nhật = cách dịch` là một thuật ngữ. Phần tiếng Nhật còn được đưa cho bộ nhận dạng, giúp
  nhận đúng tên người, địa danh và tên dự án.
- Bấm **Lưu**, rồi **Bắt đầu** để áp dụng. Nội dung nằm trong `meeting.md` trên máy bạn.

## 5. Họp qua Microsoft Teams

Có hai cách:

| | Nguồn = loa / tai nghe | Nguồn = Phụ đề Teams |
|---|---|---|
| Nhận dạng tiếng Nhật | tinyasr (hoặc Whisper) trên máy bạn | Teams |
| Tên người nói | Không | Có |
| Dùng với YouTube, Zoom, Meet | Được | Không |

**Dùng phụ đề Teams:**

1. Trong cuộc họp, bấm **Captions** (hoặc **More → Captions**).
2. Trong cài đặt phụ đề, đặt **Spoken language** là **Japanese**. Giữ khung phụ đề mở.
3. Trong Dam-san simulator, chọn **Nguồn → Phụ đề Teams (có tên người nói)**, bấm **Bắt đầu**.

Chỉ những câu xuất hiện sau khi bấm Bắt đầu mới được dịch.

Nếu dùng loa/tai nghe, chọn đúng thiết bị mà Teams đang phát, vì Teams có thể không dùng loa mặc định.
Khi chia sẻ cả màn hình, người khác sẽ thấy cửa sổ phụ đề; hãy chỉ chia sẻ cửa sổ cần thiết.

## 6. Trả lời bằng tiếng Nhật

Bấm **Trả lời…** (F2).

![Khung trả lời](docs/images/04-tra-loi.png)

1. Gõ ý bằng tiếng Việt hoặc tiếng Anh, chọn độ gập người, bấm **Tạo câu** (Ctrl+Enter).

   Hoặc **giữ nút 🎤 (F4)**, nói tiếng Việt, thả ra: app ghi thành chữ rồi tự tạo câu. Nhận dạng chạy trên
   máy bằng [tinyasr](https://github.com/dkaraush/tinyasr), dùng micro mặc định của Windows. **Tắt mic Teams
   trước khi nói**, nếu không cả phòng nghe thấy. Model chỉ nhận tiếng Việt, từ tiếng Anh chen vào dễ bị ghi
   sai, nên đọc lại ô chữ và dòng Nghĩa.

   | Chế độ | Giọng điệu | Dùng khi |
   |---|---|---|
   | Gập 30° · Dân công sở ngoan hiền (mặc định) | です・ます | Họp bình thường |
   | Gật 5° · Anh em cây khế | Thân mật | Đồng nghiệp thân |
   | Gập 90° · Khách là thượng đế | Kính ngữ | Khách hàng |
   | Dogeza · Lỡ tay xóa database | Xin lỗi sâu nhất | Sự cố nghiêm trọng |
2. Đọc dòng **Nghĩa** để chắc câu đúng ý bạn.
3. Bấm **Nghe mẫu** (giọng nữ hoặc nam, ba mức tốc độ) và đọc theo vài lần.
4. Đọc to các dòng **phiên âm màu vàng**, mỗi dòng một hơi. Hoặc **Sao chép tiếng Nhật** để dán vào chat.

- **Gợi ý trả lời:** đề xuất 3 câu theo nội dung đang họp.
- **Câu có sẵn** (Xin nói lại, Nói chậm hơn, Xác nhận sau, Đã hiểu, Xin chờ, Cảm ơn): hiện ngay, dùng để
  câu giờ trong lúc chờ soạn câu dài.

Phiên âm tiếng Việt chỉ gần đúng và không thể hiện ngữ điệu. Với khách hàng quan trọng, nhờ người biết
tiếng Nhật xem trước.

Tiếng nghe mẫu chỉ phát ra thiết bị bạn chọn. Muốn người trong Teams nghe thấy thì cần một thiết bị âm
thanh ảo làm micro (không kèm theo app).

## 7. Cấu hình

`config.toml`, sửa xong thì mở lại app.

| Khóa | Ý nghĩa |
|---|---|
| `audio.min_rms` | Ngưỡng tiếng nói. Tăng nếu ồn nền bị nhận thành chữ, giảm nếu mất tiếng nhỏ |
| `audio.soft_segment_s`, `short_silence_ms` | Đoạn dài hơn mức này thì chỉ cần nghỉ ngắn là cắt |
| `audio.max_segment_s` | Nói liên tục thì cắt sau tối đa bấy nhiêu giây |
| `asr.engine` | `tinyasr` (mặc định, chữ hiện ngay khi đang nói, chạy bằng CPU) hoặc `whisper` |
| `asr.device` | `GPU`, `NPU` hoặc `CPU` |
| `translate.backend` | `cli` (tài khoản đã đăng nhập) hoặc `api` (`ANTHROPIC_API_KEY`) |
| `translate.final_model` | Model dịch |
| `translate.history_lines` | Số câu trước đó gửi kèm làm ngữ cảnh |

Đoạn càng ngắn thì phụ đề càng nhanh nhưng dễ cắt giữa cụm từ.

## 8. Xử lý sự cố

| Hiện tượng | Cách xử lý |
|---|---|
| Thanh Âm thanh không nhảy | Chọn lại Nguồn đúng thiết bị đang phát |
| "Chưa đăng nhập Claude" | Bấm **Đăng nhập Claude**, xong thì bấm Bắt đầu lại |
| "Không thấy phụ đề Teams" | Bật Captions trong cuộc họp và giữ khung mở |
| "Phụ đề Teams không phải tiếng Nhật" | Đổi Spoken language sang Japanese |
| "Máy chưa có giọng tiếng Nhật" | Chạy lại `Setup.cmd`, hoặc thêm giọng trong Settings |
| Hiện chữ Nhật nhưng `[không dịch được: …]` | Chạy `uv run python -m translator --check` trong thư mục app để xem lý do; thường do chưa đăng nhập, `claude` cũ (lỗi `unknown option --safe-mode`: chạy `claude update`) hoặc tài khoản không dùng được model trong `config.toml` |
| Tên riêng bị nhận sai | Thêm vào Thuật ngữ trong Hồ sơ họp |
| Phụ đề trễ nhiều | Tắt Bản nháp nhanh, đóng bớt ứng dụng dùng GPU, hoặc giảm `soft_segment_s` |
| `Setup.cmd` báo lỗi khi `uv sync` | Đóng app rồi chạy lại |

Chạy thử trên file ghi âm (WAV 16-bit):

```powershell
uv run python -m translator --wav test.wav
uv run python -m translator --wav test.wav --asr-only
uv run python -m translator --list-devices
```

## 9. Dữ liệu đi đâu

- **Nguồn loa/tai nghe:** âm thanh được nhận dạng trên máy, không gửi đi.
- **Nguồn Phụ đề Teams:** Teams nhận dạng; app đọc chữ trên cửa sổ họp.
- **Claude:** nhận chữ tiếng Nhật, hồ sơ họp, lịch sử câu và nội dung bạn gõ ở khung trả lời.
- **Trên máy:** chữ Nhật và bản dịch được ghi vào `logs/`. Xóa thư mục này nếu không muốn giữ.

## 10. Giới hạn

- Không nghe micro của bạn.
- Nguồn loa/tai nghe không phân biệt người nói; nhiều người nói chồng hoặc nhạc nền làm giảm chất lượng.
- Bản dịch trễ vài giây so với lời nói và có thể sai; kiểm tra lại các con số, tên và cam kết quan trọng.
- Đọc phụ đề Teams dựa vào giao diện hiện tại của Teams, bản cập nhật Teams có thể làm hỏng.
