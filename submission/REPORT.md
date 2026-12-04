# Báo cáo công bố orders

## R1 · Chất lượng và đối soát

Nguồn số liệu: `results/quality.json` (khóa `integration`), `results/integration.json`, `results/gate.json` (`hold.order_diffs`).

Trên 4.262 envelope, kết quả SQL Q01–Q06 lần lượt là: accuracy 32/4.054 lỗi (`HOLD`), consistency 8/2.000 (`HOLD`), completeness 9/4.252 (`QUARANTINE`), validity 27/4.252 (`QUARANTINE`), uniqueness 162/4.090 (`WARN`) và timeliness 60/4.252 (`PASS`, đạt 98,59% so với ngưỡng 95%). Q05 và Q06 có severity và action khi thất bại là `WARN`; nếu đổi action thành `HOLD`, Q05 sẽ chặn lô ngay cả khi các lỗi nghiêm trọng khác đã được xử lý, còn Q06 vẫn đạt ngưỡng (thông báo nhận muộn riêng là `WARN`). Kết quả tích hợp ghi nhận 150 replay, 107 bản ghi quarantine, 1.992 hàng Silver sau phục hồi và công bố Gold một lần. Gold đối soát số hàng và số tiền theo từng nhóm `(cutoff_utc, order_date_utc, region, currency)` để tránh sai lệch giữa các nhóm triệt tiêu nhau khi cộng tổng. Trong `gate.json`, O-1042 có 240.000 VND ở Silver nhưng 480.000 VND ở candidate do cộng trùng; cổng trả `HOLD/GROUP_MISMATCH` và giữ pointer `gold-prev`.

## R2 · Nguồn đối chứng

Nguồn số liệu: `results/quarantine.jsonl` (dòng `rule_id` = `Q01`), `data/integration/order_events.jsonl` (đọc dòng theo `raw_ref`), `data/integration/payments_ledger.csv`.

Đơn `O-01136`, `source_seq=2`, có `ingest_id=orders:2:369` bị Q01 ghi nhận với mã `ACCURACY_MISMATCH` và `raw_ref=order_events.jsonl#L370`. Dòng 370 có `amount_vnd=256500` là số nguyên không âm và `status=paid` hợp lệ, nên qua Q04; tuy nhiên ledger cùng khóa ghi 256.000 VND, chênh 500 VND. Q04 chỉ kiểm kiểu và miền giá trị, còn Q01 dùng phép nối theo `(order_id, source_seq)` để kiểm tính chính xác so với nguồn đối chứng. Hệ thống thực tế cần ledger giao dịch đáng tin cậy từ hệ thống thanh toán hoặc sổ kế toán, có khóa và phiên bản giao dịch tương ứng để đối soát độc lập.

## R3 · Hợp đồng và RACI

Nguồn số liệu: `results/ci/results.xml`, `results/ci/summary.json`, `contracts/ownership.yaml`.

JUnit có ba ca, trong đó hai ca bị chặn đúng kỳ vọng: `minor_rename` trả `BREAKING_REQUIRES_MAJOR/SKIPPED` vì đổi tên là xóa và thêm cột bắt buộc, còn `major_unapproved` trả `MISSING_CONSUMER_APPROVAL/SKIPPED` vì chưa đủ phê duyệt. Ca `major_approved` trả `MIGRATION_VERIFIED/PASS` sau khi CI kiểm phiên bản, phê duyệt gắn SHA-256 của candidate, migration alias và fixture. Tôi đề xuất từ 1.4.0 thêm `order_status` optional ở 1.5.0, giữ song song với `status` trong 30 ngày, rồi chuyển sang 2.0.0 sau khi consumer hoàn tất chuyển đổi. Theo `contracts/ownership.yaml`, cả `revenue_dashboard`, `cancel_training_set` và `orders_agent` đều phải phê duyệt candidate, còn `orders_owner` chịu trách nhiệm cuối cùng. RACI: R = `orders_steward`, `platform_custodian`; A = `orders_owner`; C = `privacy_officer`, `revenue_dashboard`, `cancel_training_set`, `orders_agent`; I = không được khai báo trong ownership. Chưa có kết quả S2 để đối chiếu datacontract-cli.

## R4 · Lineage và độ phủ

Nguồn số liệu: `results/lineage/deck/events.jsonl`, `results/lineage/deck/impact.json`, `results/lineage/full/impact.json`.

Job `normalize_orders` có run ID `7924f02e-8cad-5692-bb04-7b3993fccb16`, được ghi bằng cặp sự kiện START và COMPLETE. Đường phụ thuộc kỳ vọng là `source.orders/status` → `bronze.order_events/after.status` → `silver.orders/status` → `serving.orders_agent/order_status`. Ca deck chỉ quan sát hai cạnh cuối nên coverage là 2/3; BFS trên cạnh quan sát xác nhận `CONFIRMED_IMPACT` từ Bronze tới view, nhưng từ source chỉ là `POSSIBLE_IMPACT` khi bổ sung cạnh kỳ vọng. Cần cặp START/COMPLETE hợp lệ của job ingest cùng batch, trong đó COMPLETE công bố cạnh source → Bronze; ca full đã ghi nhận 3/3 và xác nhận tác động từ source tới view.

## R5 · Quyền đọc và lưu giữ

Nguồn số liệu: `results/audit.jsonl`, `results/access.json`, `results/pii.json` (`errors`), `docs/LEGAL_NOTES.md`.

Request `req-01` của `agent_north` được `ALLOW_REGION`, thực hiện một SQL có tham số NORTH, trả O-1042 với email `n***@orders.invalid` và ghi chú `Gọi [PHONE] trước khi giao.`; `req-03` yêu cầu SOUTH bị `REGION_DENIED`, không trả hàng và không chạy SQL. Detector ghi 78 TP, 0 FP, 0 FN, precision và recall đều 100%, `errors=[]` trên tập đánh giá, nhưng nhãn `restricted` vẫn bảo vệ cột định danh khi regex bỏ sót thông qua projection và chính sách quyền đọc. Theo [LEGAL_NOTES](../docs/LEGAL_NOTES.md), Luật 91/2025/QH15 Điều 2 khoản 1, 11 và Nghị định 356/2025/NĐ-CP Điều 3 khoản 1, 7, 11 yêu cầu xem xét bảo vệ họ tên, điện thoại, CCCD, email và `customer_id` có thể liên kết cá nhân. View giới hạn cột và vùng, che email và harness thay span PII, nhưng mã đơn và email đã che vẫn có khả năng liên kết nên chưa thể coi là khử nhận dạng hoàn toàn. Tôi đề xuất lưu `results/quarantine.jsonl` và dữ liệu gốc liên quan tối đa 30 ngày để đối soát, phát lại, giới hạn quyền truy cập và xóa sớm khi hết mục đích; đây là thời hạn vận hành đề xuất, căn cứ Luật 91 Điều 3 khoản 2–4, Điều 14 khoản 1, 3 và Nghị định 356 Điều 9 khoản 2 điểm b–c, không phải thời hạn bắt buộc chung theo luật. Ngoại lệ lưu giữ cần ghi lý do và người phê duyệt, đồng thời xử lý yêu cầu xóa của chủ thể theo Điều 5 khoản 2–5 Nghị định 356.
