# LitLens — Tổng quan dự án và thư viện paper

**SRS v0.1 · Bản đề xuất · 02/12/2026**

## 1. Mục tiêu và phạm vi

Khi quay lại LitLens, người nghiên cứu cần biết dự án nào đang có việc chờ, việc đó liên quan đến những bài nào và mở được đúng danh sách để tiếp tục. Khi bắt đầu review mới, họ cần tìm lại bài đã đọc, PDF và lý do từng giữ hoặc loại bài trong review trước.

Hiện workspace mở ở bước tìm kiếm. Mỗi bản ghi Paper thuộc một project và chứa cả thông tin thư mục, đường dẫn PDF, quyết định sàng lọc và JSON bóc tách. Bản mở rộng thêm hai điểm vào **Dự án** và **Thư viện paper**. Bốn bước nghiệp vụ hiện tại tiếp tục xử lý tập bài của project đang mở.

| Đợt | Kết quả người dùng nhận được | Story |
|---|---|---|
| 1. Tổng quan | Chọn project, biết việc còn chờ, mở đúng tập bài | US-PL-01–02 |
| 2. Tái sử dụng | Tìm lại paper từ project cũ, dùng PDF trong review mới, đối soát nguồn | US-PL-03–05, 08 |
| 3. Nhập kho cá nhân | Nhập CSV, DOI hoặc PDF, xử lý trùng, giữ được dữ liệu cũ | US-PL-06–07 |

Giả định cho bản đầu là thư viện dùng chung giữa các project trong cùng workspace. Phân quyền nhiều nhóm, đồng bộ Zotero và OCR tự động là các hướng mở rộng sau.

## 2. User story và tiêu chí nghiệm thu

| ID | Nhu cầu | Tình huống nghiệm thu | FR | BR |
|---|---|---|---|---|
| US-PL-01 | Là chủ review, tôi muốn nhìn thấy các dự án và việc còn chờ để chọn đúng nơi tiếp tục. | Với hai dự án A, B có dữ liệu khác nhau, tìm tên B và mở B sẽ thấy câu hỏi, tiêu chí và số liệu của B. Tải lại vẫn mở B ở Tổng quan. | FR-PL-01, FR-PL-02 | BR-PL-01 |
| US-PL-02 | Là người sàng lọc, tôi muốn mở danh sách từ một con số để xử lý ngay. | A có 5 bài giữ lại còn thiếu PDF. Bấm số 5 trả về đúng 5 bài của A. Gắn PDF thành công cho một bài, quay lại thấy 4. | FR-PL-03, FR-PL-04 | BR-PL-01, BR-PL-02 |
| US-PL-03 | Là người quay lại một đề tài, tôi muốn tìm paper từng đọc và xem nó đã được dùng ở đâu. | Một DOI xuất hiện ở A và B. Tìm DOI trả về một hồ sơ, mở được PDF hiện có và xem riêng quyết định, lý do của A và B. | FR-PL-05, FR-PL-06 | BR-PL-03, BR-PL-04 |
| US-PL-04 | Là chủ dự án C, tôi muốn thêm một bài từ thư viện để đánh giá theo tiêu chí của C. | Bài từng bị A loại. Thêm vào C hai lần chỉ tạo một bài chờ sàng lọc ở C. Sau khi C chọn giữ, A vẫn hiển thị quyết định loại. | FR-PL-07 | BR-PL-04, BR-PL-05 |
| US-PL-05 | Là người có project cũ, tôi muốn dữ liệu hiện có xuất hiện trong thư viện để tiếp tục công việc. | Sau chuyển đổi và chạy lại, mở được bài, PDF và JSON đã sửa bằng ID project/paper cũ. Xóa project thử nghiệm vẫn mở được PDF từ thư viện và project còn sử dụng nó. | FR-PL-08, FR-PL-09 | BR-PL-03, BR-PL-06 |
| US-PL-06 | Là người đang giữ bảng đọc bài, tôi muốn nhập dữ liệu cũ và biết chính xác dòng nào đã vào thư viện. | CSV có DOI mới, DOI đã biết, dòng thiếu định danh và cột ghi chú. Xem trước hiển thị cách xử lý từng dòng. Sau xác nhận, đối chiếu được hồ sơ, ghi chú gốc và nguyên nhân dòng lỗi. | FR-PL-10, FR-PL-11, FR-PL-12 | BR-PL-07, BR-PL-08 |
| US-PL-07 | Là người có PDF rời hoặc bài thiếu DOI, tôi muốn xử lý các trường hợp chưa rõ danh tính. | Thả PDF chỉ có tên tệp tạo mục chờ bổ sung. Ghép mục này với một hồ sơ đã biết mở được đúng tệp. Hai bài chỉ giống tiêu đề vẫn chờ quyết định người dùng. | FR-PL-13, FR-PL-14 | BR-PL-03, BR-PL-07 |
| US-PL-08 | Là người kiểm tra review, tôi muốn đối soát nguồn bài cũ với thống kê project. | Nhập 10 bài vào thư viện, chọn đưa 3 bài mới vào C. C ghi nhận 3 bài từ thư viện, 3 chờ sàng lọc, 0 đã sàng lọc. Số liệu lượt tìm kiếm giữ nguyên. | FR-PL-15 | BR-PL-05, BR-PL-09 |

## 3. Yêu cầu chức năng (FR)

| ID | Hành vi cần triển khai |
|---|---|
| FR-PL-01 | Trang Dự án cho tìm theo tên, hiển thị câu hỏi nghiên cứu, hoạt động nghiệp vụ gần nhất và số bài chờ sàng lọc của từng project. Sắp xếp mặc định theo hoạt động gần nhất. |
| FR-PL-02 | Chọn project mở Tổng quan với câu hỏi, tiêu chí giữ/loại, bảng việc chờ và lối vào bốn bước hiện có. Project mới hiển thị số 0 và hai hành động tìm bài hoặc chọn từ thư viện khi chức năng thư viện đã khả dụng. |
| FR-PL-03 | Mỗi mục việc chờ mở danh sách đã lọc theo project và điều kiện ở BR-PL-02. Hiển thị tổng trước phân trang và giữ bộ lọc khi người dùng quay lại từ chi tiết bài. |
| FR-PL-04 | Làm mới số đếm sau thao tác sàng lọc, gắn PDF, xử lý nghi trùng, thay schema hoặc lưu kết quả bóc tách. Nếu API lỗi, hiển thị lỗi và thao tác thử lại. |
| FR-PL-05 | Thư viện cho tìm theo DOI, tiêu đề, tác giả và lọc theo năm, project đã dùng, tình trạng PDF. Mỗi kết quả đại diện cho một hồ sơ thư viện. |
| FR-PL-06 | Chi tiết hồ sơ hiển thị metadata, tệp, nguồn nhập và danh sách project liên quan. Mỗi project có quyết định, lý do và kết quả bóc tách hiện có kèm phiên bản schema. |
| FR-PL-07 | Cho chọn một hoặc nhiều bài để thêm vào project. Trả kết quả theo bài gồm đã thêm, đã có, hoặc lỗi kèm lý do. Hiển thị PDF sẵn dùng ngay khi mở bài trong project đích. |
| FR-PL-08 | Chuyển dữ liệu hiện có sang mô hình liên kết. Giữ ID và lối truy cập theo project, trạng thái xóa mềm, lịch sử tìm kiếm, nội dung chỉnh tay và schema hash. Báo các hồ sơ nghi trùng và PDF thiếu tệp. |
| FR-PL-09 | Khi nhân bản, gỡ bài hoặc xóa project, cập nhật các liên kết tương ứng. Bản nhân giữ dữ liệu review tại thời điểm sao chép. Thay PDF trong một project tạo liên kết đến phiên bản tệp mới. |
| FR-PL-10 | Nhận CSV UTF-8 có hoặc không có BOM và danh sách DOI mỗi dòng một giá trị. Cho ánh xạ cột tiêu đề, DOI, tác giả, năm, ghi chú và dữ liệu review cũ. Giữ các cột còn lại trong bản ghi nguồn. |
| FR-PL-11 | Trước khi ghi, hiển thị từng dòng cùng kết quả dự kiến: tạo mới, khớp chính xác, nghi trùng hoặc lỗi. Cho sửa ánh xạ, xem lại hoặc hủy. |
| FR-PL-12 | Khi xác nhận, lưu các dòng hợp lệ, ghi trạng thái từng dòng và lý do lỗi. Cho sửa rồi thử lại các dòng lỗi. Lịch sử lô hiển thị tên nguồn, thời điểm, tổng dòng và số dòng theo kết quả. |
| FR-PL-13 | Nhận PDF rời sau khi kiểm tra định dạng tệp. Nếu thiếu metadata, tạo mục chờ với tên tệp gốc, cho nhập tiêu đề/DOI hoặc gắn vào hồ sơ có sẵn. |
| FR-PL-14 | Màn hình xử lý nghi trùng đặt hai hồ sơ cạnh nhau với DOI, tiêu đề, năm, tác giả và nguồn. Người dùng chọn cùng bài, hai bài riêng, hoặc để chờ. Lưu quyết định để lần nhập lại nhận biết cặp đã xử lý. |
| FR-PL-15 | Trong project, hiển thị số bài đến từ thư viện, nguồn đầu tiên của từng bài và các nguồn gặp lại. Từ số liệu mở được danh sách đối soát, phân biệt bài chờ với bài thực sự đã sàng lọc. |

## 4. Quy tắc nghiệp vụ (BR)

| ID | Quy tắc |
|---|---|
| BR-PL-01 | Phạm vi đếm là các bài đang hoạt động của đúng project. Hoạt động gần nhất gồm tạo/sửa project, thêm/gỡ bài, quyết định sàng lọc, cập nhật PDF hoặc bóc tách. Mở màn hình chỉ đọc giữ nguyên thời điểm này. |
| BR-PL-02 | “Chờ sàng lọc” đếm bài pending. “Thiếu PDF” đếm bài include chưa có tệp khả dụng. “Nghi trùng” đếm cặp chưa xử lý, mỗi cặp một lần. “Schema cũ” đếm bài include đã có JSON với hash khác schema hiện hành hoặc thiếu hash. Các mục có thể giao nhau, không cộng thành phần trăm hoàn thành. |
| BR-PL-03 | Một DOI đã chuẩn hóa xác định một hồ sơ thư viện. Thiếu DOI vẫn cho lập hồ sơ theo tiêu đề. Với dữ liệu cũ/chức năng nhập kho, tương đồng tiêu đề chỉ tạo gợi ý. Hai DOI khác nhau không tự gộp. Nếu một project cũ có nhiều bản ghi ứng với cùng hồ sơ, giữ nguyên lịch sử và đưa trường hợp đó vào danh sách đối soát. |
| BR-PL-04 | Metadata, phiên bản PDF và nguồn tài liệu thuộc thư viện. Quyết định, lý do, ghi chú review và JSON bóc tách thuộc project. Thêm bài vào review mới đặt pending và để trống kết quả bóc tách của project đích. Dữ liệu cũ hiển thị kèm xuất xứ. |
| BR-PL-05 | Một thao tác thêm, gửi lại yêu cầu hoặc thêm đồng thời cùng hồ sơ vào cùng project chỉ tạo một liên kết hoạt động. Với liên kết đã gỡ, cho người dùng chọn khôi phục và hiển thị quyết định cũ trước khi xác nhận. |
| BR-PL-06 | Thư viện giữ bản PDF độc lập với vòng đời thư mục project. Chỉ chuyển liên kết sau khi kiểm tra bản lưu mới đọc được và khớp nội dung gốc. Migration có thể tiếp tục sau gián đoạn. Project khác và thư viện vẫn truy cập được tệp sau khi xóa project nguồn. |
| BR-PL-07 | Dòng CSV có ít nhất DOI hợp lệ hoặc tiêu đề. DOI có giá trị sai định dạng được báo để sửa. Dữ liệu nhập giữ nguồn, số dòng và giá trị gốc. Metadata xung đột và ghi chú từ nguồn khác được lưu để đối chiếu. Ghi chú hoặc quyết định lịch sử nhập từ CSV chỉ trở thành dữ liệu review hiện hành sau thao tác riêng của người dùng trong project. |
| BR-PL-08 | Xem trước và hủy giữ nguyên kho. Lúc xác nhận phải kiểm tra lại trùng trên trạng thái hiện tại. Ghi kết quả dòng cùng thay đổi dữ liệu trong một giao dịch. Gửi lại cùng lô hoặc thử lại sau gián đoạn bỏ qua dòng đã ghi thành công. |
| BR-PL-09 | Chỉ thêm vào kho chưa làm tăng số liệu project. Với bài đưa từ kho vào project lần đầu, ghi nguồn “Thư viện” riêng với nguồn từ lượt tìm kiếm. Bài đã có trong project chỉ bổ sung dấu vết nguồn. Số bài duy nhất tính theo liên kết hoạt động, số đã sàng lọc tính theo quyết định include/exclude. |

## 5. Gợi ý triển khai cho LitLens

Giữ bảng papers làm bản ghi theo project để các module hiện tại tiếp tục dùng paper_id. Thêm hồ sơ thư viện, liên kết từ papers tới hồ sơ, danh mục phiên bản tệp và nguồn nhập có thể trỏ tới lô/dòng CSV. PaperSource hiện yêu cầu run_id nên nguồn thư viện cần biểu diễn riêng. Một lần nhập từ thư viện không sinh lượt tìm kiếm giả. Với PDF dùng chung, project tham chiếu phiên bản tệp cụ thể.

Triển khai theo từng đợt trong bảng phạm vi. Khi thay đổi API, cập nhật FastAPI, xuất lại contracts/openapi.json và sinh lại kiểu cho slr-web. Tận dụng bộ chuẩn hóa DOI hiện có. Dùng chung điều kiện lọc giữa truy vấn đếm và truy vấn danh sách.

## 6. Kịch bản kiểm tra xuyên suốt

1. Chuẩn bị project A và B có cùng DOI, quyết định trái nhau, một PDF và một kết quả bóc tách đã chỉnh tay. Ghi nhận trạng thái và số liệu từng project trước khi chuyển đổi.
2. Chuyển đổi hai lần. Tìm DOI thấy một hồ sơ và hai lịch sử. Mở các bài theo ID cũ, so sánh PDF, quyết định, JSON và số liệu với dữ liệu ban đầu.
3. Tạo C. Thêm hồ sơ vào C từ hai yêu cầu đồng thời. Tổng quan C có một bài chờ, nguồn Thư viện và PDF sẵn dùng. Sàng lọc ở C rồi kiểm tra lại quyết định ở A, B.
4. Nhập CSV có tiếng Việt, DOI đã biết, dòng lỗi và bài thiếu DOI có tiêu đề gần giống. Hủy lần xem trước đầu tiên. Xác nhận lần sau, thử lại sau gián đoạn và đối chiếu tổng số dòng, số hồ sơ, ghi chú cùng danh sách nghi trùng.
5. Nhập PDF chỉ có tên tệp, ghép vào hồ sơ, xóa project nguồn trong bộ dữ liệu thử. Từ thư viện và project còn lại vẫn mở được bản PDF tương ứng.

**Hoàn tất một đợt** khi các story thuộc đợt đó chạy được qua giao diện với dữ liệu lưu bền vững, tiêu chí nghiệm thu tương ứng đạt, và luồng tìm kiếm, PDF, bóc tách, tổng hợp trên project hiện có vẫn hoạt động.
