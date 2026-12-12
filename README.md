# Termux Roblox SVV Multi-Tab Tool

Tool Python chạy trên **Termux (Android)** dùng để mở và tự động Rejoin (Auto-RJ) vào **Server VIP (SVV)** cho nhiều tab / bản clone Roblox cùng lúc. Không cần cài thêm thư viện ngoài (`pip`), chỉ cần Python 3 có sẵn của Termux.

## Tính năng chính

- **Quét & lưu nhiều tab Roblox**: Tự động tìm các package Roblox / bản clone (`pm list packages`), sắp xếp tự nhiên (`Tab 1`, `Tab 2`, ...), cho phép bật/tắt từng tab hoặc đặt link SVV riêng cho từng tab.
- **Hỗ trợ mọi định dạng link SVV**:
  - Share link mới: `https://www.roblox.com/share?code=...&type=Server`
  - Link VIP cũ: `https://www.roblox.com/games/<placeId>?privateServerLinkCode=...`
  - Deep link trực tiếp: `roblox://...`
  - Dạng rút gọn: `<placeId>:<linkCode>`
- **3 chế độ thực thi (`exec_mode`)**:
  - `auto`: Tự nhận diện **Root (`su`)** -> **Shizuku (`rish`)** -> **Direct (`am`/`pm`)**.
- **2 chế độ chạy**:
  - **Join SVV ngay**: Đóng tab (tùy chọn) rồi mở từng tab vào SVV với độ trễ tùy chỉnh (`launch_delay_sec`) để tránh lag/tràn RAM.
  - **Auto-Rejoin Watchdog (RJ mode)**: Theo dõi tiến trình (`pidof` / `ps`), tự động vào lại SVV nếu tab bị crash/văng, đến chu kỳ rejoin định kỳ, hoặc (tùy chọn) check Roblox Presence API qua `user_id`.

## Cài đặt trên Termux

1. Copy thư mục tool vào Termux (ví dụ `/sdcard/tool_rj` hoặc `~/tool_rj`).
2. Chạy cài đặt (cài xong sẽ tự mở bảng menu luôn, đồng thời tạo lệnh tắt `svv`):
   ```bash
   bash setup.sh
   ```
   *(Hoặc cài thủ công: `pkg update -y && pkg install -y python && python rj_svv.py`)*

## Sử dụng trên bảng menu

Khi bảng hiện ra:
- Bấm **`1`**: Gắn hoặc đổi link Server VIP (SVV).
- Bấm **`2`**: Quét các tab Roblox hiện có, chọn từng tab (`1,2` hoặc `1-3`) hoặc gõ `all` để chọn tất cả.
- Bấm **`3`**: Log acc bằng `.ROBLOSECURITY` cookie cho từng tab (hoặc nạp từ file `.txt`, yêu cầu Root).
- Bấm **`4`**: Join SVV ngay cho các tab đã chọn.
- Bấm **`5`**: Auto-Rejoin SVV (treo tự động vào lại nếu tab bị crash/văng).
- Bấm **`6`**: Tải / Xoá clone Roblox (tải từ Gofile, auto gỡ tab clone theo danh sách, hoặc xoá file APK đã tải).
- Bấm **`0`**: Thoát.

## Chạy nhanh bằng dòng lệnh (CLI)

```bash
# Mở menu tương tác
python rj_svv.py

# Quét các package Roblox đang cài
python rj_svv.py --scan

# Join SVV 1 lần cho toàn bộ tab đang bật
python rj_svv.py --join

# Join nhanh bằng 1 link SVV cụ thể
python rj_svv.py --svv "https://www.roblox.com/share?code=XXXX&type=Server" --join

# Chạy Auto-Rejoin Watchdog
python rj_svv.py --watch

# Dừng toàn bộ tab Roblox đang bật
python rj_svv.py --stop
```

## Lưu ý khi sử dụng

- **Quyền thực thi**: Chạy nhiều tab (multi-clone) trên Android / Cloud Phone thường cần quyền **Root (`su`)** để Termux gọi `am start`, `am force-stop`, `pidof` cho các package khác. Nếu máy không root, có thể dùng **Shizuku (`rish`)**.
- **Định dạng URI (`uri_mode`)**: Mặc định dùng `roblox_uri` (`roblox://navigation/share_links?...` hoặc `roblox://placeId=...&linkCode=...`). Nếu bản clone không nhận `roblox://`, đổi sang `https_uri` trong mục `Settings` hoặc `config.json`.
- **Presence API (`check_presence_api`)**: Nếu bật tùy chọn này và gắn `user_id` cho từng tab, tài khoản Roblox cần mở quyền hiển thị trạng thái online để API trả về `userPresenceType = 2` (InGame).
