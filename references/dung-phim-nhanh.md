# Dựng phim nhanh

Agent chỉ viết `series.json` và mỗi tập một tệp `tapNN.txt`. Script làm phần còn lại. Tài liệu này đủ để chạy; không cần đọc script hay tài liệu khác.

## 1. Hỏi trước

Hỏi gộp một lần những gì người dùng chưa cho biết, rồi mới làm:

- **Folder output.** Không tự đoán, không ghi vào folder nguồn.
- **Giọng đọc** `VOICEVOX` hay `ElevenLabs`, nếu bộ phim này chưa chốt.

Khóa API do người dùng đưa chỉ truyền qua biến môi trường (`ELEVENLABS_DG_API_KEY`), không ghi vào tệp.

## 2. Đọc nguồn

```text
python -X utf8 scripts/ingest_source.py --src "<folder video>" --work "<output>/work" --episodes 1-3
```

Chạy nền. Kết quả in ra là danh sách `<cue> <giây> <chữ Trung>`; dấu `~` là câu chỉ nghe được bằng ASR, dễ sai. Mở `work/TapNN/sheet.jpg` một lần mỗi tập để biết ai ở đâu, mặc gì. Không mở từng khung hình.

## 3. Viết `work/series.json`

Viết một lần cho cả bộ; tập sau chỉ thêm người, trang phục hoặc địa điểm mới.

```json
{"name": "スピード婚の夫が恋をした", "engine": "voicevox", "era": "present-day Tokyo, Japan",
 "mapping": {"唐君瑶": "藤堂 みお", "民政局": "区役所", "微信": "LINE"}, "keep_foreign": [],
 "chars": {
  "mio": {"name": "Todo Mio", "label": "藤堂 みお（主人公）", "voice": "冥鳴ひまり:14:1.12",
          "look": "a 26-year-old Japanese woman, long dark brown wavy hair parted in the middle",
          "outfits": {"biker": "dark brown leather jacket over a black top", "doctor": "white doctor's coat, blue ID badge"}},
  "narrator": {"voice": "青山龍星:13:1.1"}},
 "places": {"clinic": "indoors in a bright consultation room of a Tokyo hospital, large window, daytime"}}
```

- `label` là thẻ tên, 100% tiếng Nhật, chỉ hiện một lần trong cả bộ. `look` là phần không đổi (tuổi, tóc, mặt); quần áo để trong `outfits`, mục đầu là mặc định. Người chỉ có giọng thì bỏ `look` và `outfits`.
- `places` ghi rõ trong nhà hay ngoài trời, nơi nào ở Nhật, ngày hay đêm.
- Nếu tập trước dựng ở nơi khác, liệt kê vai đã giới thiệu trong `"introduced": ["mio"]`.
- Giọng VOICEVOX `tên:style:tốc độ`: nữ trẻ `冥鳴ひまり:14:1.12`, nữ lanh lợi `春日部つむぎ:8:1.15`, nam chính `青山龍星:13:1.10`, nam công sở `雀松朱司:52:1.15`, nam lớn tuổi `麒ヶ島宗麟:53:1.12`, ông già `ちび式じい:42:1.05`.
- Với ElevenLabs, `engine` là `elevenlabs` và `voice` là `voice_id` lấy từ `japanese_voices.json` (tìm bằng lệnh, không in cả tệp).

## 4. Viết `work/tapNN.txt`

```text
[lines]
#2 mio|私は、藤堂みお。|Tôi là Todo Mio.|わたしは、とうどう みお。
#3-5 mio|嫁いだその日に、夫は離婚の日まで決めていた。|Vừa về nhà chồng, chồng đã định sẵn ngày ly hôn.
62.5-63.8 elder|藤堂のお嬢さん。|Cô Todo.
[shots]
0 clinic mio.doctor|Close-up of {mio} looking up from her desk, calm and confident.
#3 clinic mio.doctor,yuki|Over-the-shoulder shot from behind {yuki} toward {mio}, who is speaking.
#5+1.5 clinic -|Detail insert of a marriage certificate folder on the desk.
[music]
0 longing
#12 comedy
```

- **Mốc thời gian** ở mọi phần: `#7` là lúc cue 7 bắt đầu, `#7+1.5` là muộn hơn 1,5 giây, hoặc ghi thẳng số giây nguồn. Dòng bắt đầu bằng `//` là ghi chú.
- **`[lines]`** `cue vai|lời Nhật|lời Việt|cách đọc`. Gộp cue bị ngắt giữa câu bằng `#3-5`; bỏ cue nhiễu như biển số xe. Vai `-` là chữ chỉ hiện, không đọc. Cách đọc (hiragana) chỉ cần khi có tên riêng hoặc chữ dễ đọc sai.
- **`[shots]`** `mốc nơi nhân_vật|mô tả tiếng Anh`. Cảnh đầu ở `0`. Nhân vật: `mio` (đồ mặc định), `mio.doctor`, `mio!` (chỉ giữ khuôn mặt, tự tả quần áo trong câu), nhiều người cách nhau bằng dấu phẩy, tối đa 4; `-` là không có người; `*` là chỉ có người phụ không tên. Viết `{mio}` đúng chỗ nhân vật xuất hiện, script tự thay bằng tên, ngoại hình và quần áo. Phong cách vẽ, nơi chốn và câu cấm chữ được thêm tự động.
- **`[music]`** `mốc mood`, 3–5 đoạn mỗi tập, đoạn đầu ở `0`. Mood: anticipation, longing, memory, fragile, resolution, comedy, magic, mystery, threat, plan, suspicion, discovery, outro, sting.

### Lời thoại

- Giữ đúng ý, thứ tự tiết lộ, câu lặp và sắc thái của từng câu nguồn; không tóm tắt, không thêm tình tiết. Viết lời nói tự nhiên, kính ngữ đúng quan hệ, dễ nghe với khán giả 45–80 tuổi.
- Nhật hóa **tất cả**: tên người, cách gọi, địa danh, cơ quan, tiền (元 → 円 theo mức sống, giữ tỉ lệ giữa các lần nhắc), ứng dụng (微信 → LINE, 支付宝 → PayPay), lễ tết, món ăn, nhà cửa, trang phục, biển hiệu. Áp dụng cho lời Nhật, lời Việt, nhãn, tên bộ phim và mô tả ảnh. Tên riêng viết bằng hiragana, chọn tên dễ phân biệt khi nghe. Ghi mọi tên và thuật ngữ nguồn đã đổi vào `mapping`.

### Cảnh

- 4–7 giây một cảnh, không quá 8–9 giây, tối thiểu 10–15 cảnh mỗi tập. Chia đoạn thoại dài thành cận cảnh, phản ứng, đảo vai.
- Ghi rõ cỡ cảnh và luân phiên: wide establishing, medium two-shot, over-the-shoulder, close-up, reaction, detail insert. Người đang nói câu chính phải là trọng tâm khung hình.
- Mô tả hành động và biểu cảm cụ thể. Không tả chữ trên giấy tờ, màn hình hay biển hiệu.

## 5. Kiểm rồi chạy

```text
python -X utf8 scripts/make_series.py build --work "<output>/work" --episodes 1-3
python -X utf8 scripts/make_series.py run --work "<output>/work" --episodes 1-3 --out-dir "<output>"
```

`build` xong trong vài giây và liệt kê mọi lỗi kèm số dòng, gồm cả dấu vết Trung Quốc còn sót. Sửa hết trong một lượt rồi chạy `run` **ở nền** một lần cho cả lô. Lệnh này tạo ảnh nhân vật, giọng và ảnh cùng lúc, vẽ lại ảnh hỏng, siết nhịp thoại, phối nhạc, render `1 <Tên>.mp4`, kiểm tra và nối `<Tên> - Final.mp4`.

- Cần mở sẵn VOICEVOX nếu dùng giọng này. Ảnh luôn đi qua proxy: mặc định dùng SurfProxyManager; nếu người dùng đưa cổng proxy riêng, thêm `--proxies 40001,40002`.
- Nếu dừng giữa chừng, sửa nguyên nhân rồi chạy lại đúng lệnh. Phần không đổi được giữ nguyên; tệp bị thay được chuyển vào `TapNN/old`.
- Sửa lời, cảnh hoặc nhạc: sửa `tapNN.txt` rồi chạy lại. Vẽ lại cảnh người dùng chê: `--redo 2:05,06` (tập 2, cảnh 05 và 06).
- Xem `work/overview-1.jpg` một lần để tìm ảnh vẽ sai (mặt lạ, nhân vật biến dạng, sai trang phục). Số trên ảnh là `tập:cảnh`, dùng thẳng cho `--redo`. Nếu do mô tả thì sửa mô tả rồi chạy lại.
- Người đội mũ kín hoặc che mặt mà là nhân vật đã có: ghi tên nhân vật, tả từ phía sau và kính mũ tối màu. Dùng `*` cho cảnh này từng ra búp bê hoạt hình.
- Log đầy đủ ở `work/logs`. Khi có lỗi, đọc vài dòng cuối đã in ra trước.
- Nếu kết quả báo một cảnh dài hơn 9 giây, thêm một cảnh ở giữa rồi chạy lại.

Bàn giao: đường dẫn các MP4 và bản Final, thời lượng, và phần nào chưa kiểm được. Script kiểm định dạng, phụ đề, thời lượng và ảnh trùng; không kiểm được độ hay của giọng, nhạc hay nét mặt, nên đừng nói là đã nghe hoặc xem.

## Số đo token

Đo trên cùng 3 tập (89 ảnh), làm lại từ đầu bằng quy trình này, gồm cả một lần vẽ lại ảnh hỏng:

| | Cách cũ | Quy trình này |
|---|---|---|
| Lượt gọi | 51–60 | khoảng 14 |
| Token đọc vào, gồm cache | 5,9–7,2 triệu | khoảng 1,45 triệu (giảm 76–80%) |
| Token viết ra | 58–66 nghìn | khoảng 21 nghìn (giảm 63–67%) |

Quy theo giá thì giảm khoảng 58–69%, vì phần giảm nhiều nhất là đọc cache. Lần cũ có thêm việc sửa lỗi Muse và proxy; lần đo lại đã biết trước cốt truyện và chạy trong phiên dài sẵn. Nếu một lô 3 tập vượt xa 15 lượt gọi, xem lại phần "Tiết kiệm token" trong `SKILL.md`.
