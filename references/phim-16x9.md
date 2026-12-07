# Dựng tập phim minh họa Nhật–Việt bằng Z-Image local

Với yêu cầu Z-Image local, tạo dự án **CapCut PC chỉnh sửa được**, khung 1920×1080, 25 fps, tranh Z-Image Turbo local, thoại VOICEVOX tiếng Nhật, nhạc MusicVAE local và lớp phụ đề tiếng Nhật. Thực hiện đến khi có timeline, media phụ thuộc, SRT và báo cáo QA theo [quy trình CapCut PC](capcut-pc-timeline.md). Không tự render, xuất MP4 hoặc upload CapCut web. Nếu người dùng yêu cầu xem trước bảng ánh xạ, giao đúng điểm duyệt đó trước.

Draft riêng từng tập phục vụ chỉnh sửa, QA và phục hồi. Với dựng ảnh Muse2API, dùng [workflow Muse2API → CapCut PC](dg-veo3-capcut.md). Chỉ nối các tập vào timeline tổng khi người dùng yêu cầu. Khi nối tập mới, lấy master native hiện tại, giữ phần đã chỉnh sửa và tạo phiên bản mới; xem [quy trình master](capcut-pc-master.md). Không tự khởi động lại công việc sản xuất đã được người dùng dừng.

## 1. Khôi phục tiếng Trung

Tạo thư mục dự án cho từng tập. Đọc video gốc, kiểm tra các SRT cạnh phim và trong thư mục LHtrans. So sánh đoạn đầu, giữa, cuối với hình. Nếu SRT lặp đi lặp lại cảnh báo hư cấu, tìm phụ đề mềm theo chỉ số stream hoặc đọc phụ đề gắn trên hình. Kiểm tra lời nói, tên trên màn hình và chữ trên đạo cụ theo ngữ cảnh. Lưu nguồn đã hiệu đính thành `source.zh.srt`, giữ nguyên tệp đầu vào.

Trên Windows, sau khi cài, script gọi Python và FFmpeg theo cấu hình của chính máy đó. Trong PowerShell:

```powershell
$codexDir = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE '.codex' }
$filmTool = Join-Path $codexDir 'skills\dich-thuat\scripts\film.ps1'
powershell -NoProfile -ExecutionPolicy Bypass -File $filmTool inspect .\source.mp4 .\tong-quan --step 3
powershell -NoProfile -ExecutionPolicy Bypass -File $filmTool inspect .\source.mp4 .\thoai --step 0.4 --roi 0 0.63 1 0.12
```

Lệnh đầu xuất thông tin stream và ảnh tổng quan kèm giây nguồn. Chọn vùng phụ đề trên ảnh trước khi chạy lệnh hai. ROI là x, y, rộng, cao, tính theo tỷ lệ từ 0 đến 1. Với phụ đề mềm dạng văn bản, thêm `--stream N` theo chỉ số trong `streams.json`. Với chữ gắn cứng, Codex đọc lần lượt các bảng ảnh hoặc dùng OCR sẵn có rồi so với ảnh. Kiểm khung hình dày hơn quanh thay đổi nhanh, câu ngắn và chỗ không rõ. Ghi độ chính xác thời gian nếu khôi phục bằng lấy mẫu. Nếu bản phim chỉ có tiếng, dùng công cụ nhận dạng tiếng Trung có sẵn và so lại audio; ghi rõ nếu nguồn thiếu hoặc không nghe được. Giữ thẻ “Còn tiếp” riêng khỏi thoại, chỉ thu cảnh báo hư cấu một lần nếu cần hiển thị.

## 2. Chuyển thể và lập hồ sơ series

Dùng [quy trình ánh xạ Trung–Nhật](chuyen-the-zh-ja.md) và bảng ánh xạ đã chốt của các tập trước. Ghi tên Trung → tên Nhật → cách đọc, quan hệ gia đình, địa điểm, động cơ, người biết sự việc ở từng thời điểm, giá tiền, món ăn và đạo cụ. Bảng con số phải khớp lời Nhật, bản Việt, cách đọc và hình. Hệ số tiền ×10 và bối cảnh Yokohama là lựa chọn riêng của series Yui. Viết thoại Nhật theo người nói, kính ngữ, sắc thái; viết tiếng Việt từ nghĩa đã đối chiếu với gốc. Đọc thử những câu phủ định, mỉa mai, nói lắp, giá tiền và câu kết.

Tạo `episode.json` ở gốc dự án. Mẫu hoàn chỉnh đi kèm bộ cài tại `Mau-Tap02/episode.json`. Với tập mới, dùng `prepare` để khởi tạo từ SRT:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File $filmTool prepare .\source.zh.srt .\episode.json
```

- `version` bằng 1. `source_srt`, các đường dẫn ảnh và nhạc riêng là đường dẫn tương đối tính từ JSON. `source_seconds` là thời lượng hình gốc, gồm cả khoảng lặng sau câu cuối. Lấy từ ffprobe; mặc định dùng cuối cue cuối.
- `lines` có đúng thứ tự và ID chuỗi của SRT nguồn. Mỗi mục có `ja`, `vi` trên một dòng và `role` trỏ vào `voices`. Dùng `null` cho chữ chỉ hiện trên hình. `reading` tùy chọn dành cho cách đọc số/tên khó; JA hiển thị vẫn giữ chính tả thường. Có thể đặt `min_seconds` để giữ thêm một nhịp cho một cue, như câu mở đầu của tập mẫu. Khi nguồn có markup, tách lớp trình bày khỏi lời thoại trước khi khóa bản SRT thuần văn bản.
- `voices` gắn vai trong series với `name` (tên giọng VOICEVOX), `style` (ID số), `speed`, `pitch`. Ví dụ Yui dùng 四国めたん 2, Naoki dùng 青山龍星 13, mẹ và nhân viên dùng 九州そら 16 với sắc thái khác nhau. Tốc độ và cao độ có thể thay đổi theo vai. Giữ hồ sơ vai và ảnh tham chiếu có thể mang sang tập sau.
- `shots` gồm các trường `at` (giây theo **phim nguồn**), `image`, `crop` và `purpose`. Cú đầu bắt đầu tại 0. Crop là [trái, trên, tỷ lệ chiều rộng] trong khung 16:9 chuẩn của tranh; [0,0,1] dùng toàn khung, [0.35,0,0.6] lấy cận bên phải. Tỷ lệ áp dụng cả hai chiều. Tất cả hình, nhãn và mốc cắt tự dãn theo lời đọc.
- `labels` tùy chọn gồm `from`, `to` theo giây nguồn, `ja`, `vi` cho tên nhân vật, nơi chốn hoặc chuyển thời gian. `fiction: true` bật nhãn hư cấu ở chân khung.
- `music` dùng `from/to` theo giây nguồn để nhạc theo cảnh và tự hạ dưới lời thoại; mỗi cue có `purpose` giải thích chức năng kể chuyện. `music_silence` ghi khoảng không có nhạc. Đọc [hướng dẫn nhạc và schema](nhac-theo-canh.md) trước khi lập cue sheet. Dạng cũ `{"after":"23","preset":"piano1","gain":0.6}` vẫn dùng được cho đoạn piano trong khoảng nghỉ; không lấy dạng này làm mặc định cho mọi cảnh. Mảng rỗng cho phim chỉ có giọng.

## 3. Tạo tranh và dựng cỡ cảnh

Codex lập danh sách các địa điểm, hành động, vật chứng và phản ứng chính, chia thành các cú máy trước khi tạo tranh. Lưu ảnh tham chiếu nhân vật, prompt, đồ mặc, tay cầm đạo cụ, vị trí bàn và hướng nhìn trong thư mục dự án. Dùng Z-Image Turbo local cho tranh mới 16:9, kế thừa runtime/model đã kiểm trên máy. RTX 3060 12 GB hiện tại dùng Q5_K_M đã cài; lưu seed, prompt, tham số và log thực chạy. Không tải model trùng hoặc khởi chạy thêm worker GPU khi worker hiện có đang hoạt động. Chọn ngân sách bộ nhớ theo tải thực tế; chỉ báo tối ưu hiệu quả sau khi đo. Nếu thiếu runtime, kiểm môi trường và nguồn model trước khi cài; không tự chuyển sang dịch vụ ảnh cloud. Nguồn video chỉ phục vụ đọc thoại, hiểu diễn biến và đối chiếu. Danh sách đầu vào của trình dựng chỉ gồm tranh tĩnh và âm thanh được tạo riêng.

- Toàn cảnh mở địa điểm mới hoặc xác lập vị trí nhân vật. Ví dụ toàn quán trước cuộc gọi, toàn bàn khi nhân viên đến.
- Trung cảnh mang lượt thoại và tương tác. Đổi góc theo người nói hoặc người nghe đang phản ứng; giữ trục nhìn, sắc sáng và tư thế liên tục.
- Cận/đặc tả cho chi tiết quyết định hoặc phản ứng: món cua khi Naoki đọc giá, mặt Yui khi hỏi ai sẽ trả tiền. Nếu crop làm mất mắt, tay, đạo cụ hoặc vỡ nét, tạo tranh gần riêng. Chừa khoảng đặt phụ đề ở chân khung.
- Mỗi cú dùng một tranh; có thể giữ tĩnh hoặc thêm chuyển động crop chậm bằng keyframe native. Kiểm cả crop đầu và cuối, không cắt mất mặt/tay/đạo cụ cần thiết. Ghi lý do của từng cú và xem bảng tranh liền nhau để phát hiện nhảy trục, nhầm người hoặc mâu thuẫn hành động. Nhịp dựng đi theo câu chuyện; số tranh, số cú và số đoạn nhạc tùy tập.
- Kiểm tra chữ trên hóa đơn và điện thoại bằng mắt. Với đạo cụ cần đúng tuyệt đối, đặt chữ Nhật có thể kiểm soát ở lớp đồ họa trước khi xuất tranh cuối.

## 4. Chuẩn bị thoại và phối nhạc

Lập cue sheet theo sự kiện, điểm nhìn và thông tin đã tiết lộ. Ghi motif, lý do vào/ra và khoảng lặng; không tự lấp mọi khoảng nghỉ. Thực hiện [nhạc theo cảnh](nhac-theo-canh.md) và [MusicVAE local](musicvae-capcut.md). Giữ rõ giai điệu do MusicVAE sinh và phần phối nhiều bè do arranger tạo. Lời bài hát được VOICEVOX đọc không được báo là giọng hát.

1. Chạy scripts/prepare_capcut_audio.py với episode.json và thư mục audio-pc-v1 để tạo thoại, timeline sau giãn lời và JA_VI.srt. Tái dùng cache theo nội dung/giọng/engine; role=null chỉ hiện chữ.
2. Chạy scripts/musicvae_arrange.py với musicvae-plan-v1.json và thư mục musicvae-score-v1. Mốc plan là giây nguồn; nhạc được chuyển mốc cùng thoại, giữ fade/ducking/khoảng lặng.
3. Chạy scripts/prepare_pc_audio_package.py với audio-pc-v1/timeline.json, musicvae-score-v1 và thư mục mới pc-audio-package-v1. Công cụ tách từng câu thoại/cue nhạc và kiểm tái ghép thoại byte-exact. Khi nhạc chồng cue, dùng full stem theo package; không nhập thêm bản nhạc trùng.

Dùng Python và thư viện đã cấu hình; xem lệnh PowerShell trong [CapCut PC](capcut-pc-timeline.md). Đầu ra mới dùng thư mục phiên bản mới, giữ các bản đã duyệt. Khi sửa lời hoặc thời gian, tạo lại audio/score/package liên quan trước khi dựng timeline.

## 5. Dựng timeline CapCut PC và nghiệm thu

Dùng scripts/build_pc_timeline.py của skill với **thư mục tập** và package âm thanh cụ thể. Chạy --check-only để kiểm nguồn vào, rồi --deploy để thêm project vào CapCut PC. Công cụ chỉ gọi sáu API authoring local, chuyển mọi mốc nguồn qua cùng timeline 25 fps, giữ riêng ảnh/crop/keyframe, thoại theo vai, nhạc, phụ đề JA và nhãn. Media và font được lưu bền vững; không nhập MP4 ghép phẳng.

Kiểm số cue, ID, nội dung, vai, thời gian, ảnh phủ kín, file media/font, audio hash, clip thừa/thiếu và mức âm thanh. QA số không thay nghe/xem. Trong CapCut PC, kiểm media online, chữ Nhật, bố cục phụ đề, crop đầu/cuối, thứ tự lớp, cách đọc tên/số, vào/ra nhạc và câu kết. Nếu không mở được UI, ghi structure_validated_ui_review_pending; không báo đã xem/nghe.

Bàn giao đường dẫn project CapCut PC, thư mục media, phụ đề và báo cáo cùng các điểm chưa xác minh. Với series, theo dõi đủ số tập được giao và phân biệt source/translation/art/audio/native draft/UI/listening; một tập mẫu không phải cả series.

Chỉ khi người dùng yêu cầu xuất video rõ ràng mới export từ CapCut PC và QA file xuất. Các script render FFmpeg cũ là công cụ tương thích lịch sử, không thuộc quy trình mặc định. Không gọi chúng để thay timeline native hoặc vượt qua bước kiểm CapCut PC.
