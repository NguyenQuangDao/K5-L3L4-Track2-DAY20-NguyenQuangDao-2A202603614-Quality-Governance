# Báo cáo công bố orders

Trả lời năm câu R7 bằng kết quả của chính lần chạy đã nộp. Mỗi câu 3–6 câu văn, toàn báo cáo tối đa 2 trang. Nêu số đo hoặc ID, đường dẫn và cơ chế tạo kết quả.

Giữ các tiêu đề và viết câu trả lời ngay dưới dòng nguồn số liệu.

## R1 · Chất lượng và đối soát

Trên dữ liệu tích hợp, từng chiều có bao nhiêu đơn vị lỗi và action nào được áp dụng? Rule nào dùng `WARN` thay cho `HOLD`, và điều gì xảy ra nếu đổi mức? Vì sao Gold so theo nhóm? Dẫn chênh lệch O-1042.

Nguồn số liệu: `results/quality.json` (khóa `integration`), `results/integration.json`, `results/gate.json` (`hold.order_diffs`).

Sáu chiều trên 4.252 sự kiện tích hợp cho: Q01 32/4.054 `HOLD`, Q02 8/2.000 `HOLD`, Q03 9/4.252 `QUARANTINE`, Q04 27/4.252 `QUARANTINE`, Q05 162/4.090 `WARN`, Q06 60/4.252 `PASS` (98,59% ≥ 95%, kèm `late_receipt_notice: WARN`), nên `intake_action` = `HOLD`. Q05 và Q06 dùng `WARN` vì 150 replay ít-nhất-một-lần đã được Silver khử trùng an toàn và bản tin trễ vẫn mang dữ liệu hợp lệ. Nếu nâng chúng lên `HOLD`, một replay Kafka bình thường sẽ chặn cả lô Gold 1.630 dòng / 358.429.000 VND / 42 nhóm dù số liệu sau khử trùng đúng. Gold đối soát theo nhóm `(cutoff_utc, order_date_utc, region, currency)` vì sai lệch trái dấu giữa hai vùng hoặc hai ngày sẽ triệt tiêu khi cộng tổng nhưng vẫn làm sai báo cáo theo lát cắt. Trong `results/gate.json`, O-1042 bị cộng lặp thành 480.000 VND so với 240.000 VND ở Silver, làm nhóm `(2026-12-03, NORTH, VND)` lệch 700.000 so với 460.000 VND, nên cổng trả `HOLD / GROUP_MISMATCH` và giữ con trỏ `gold-prev`.

## R2 · Nguồn đối chứng

Chỉ ra một đơn cụ thể bị Q01 bắt nhưng qua Q04. Vì sao validity chưa đủ để bảo đảm accuracy và hệ thật cần nguồn đối chứng gì?

Nguồn số liệu: `results/quarantine.jsonl` (dòng `rule_id` = `Q01`), `data/integration/order_events.jsonl` (đọc dòng theo `raw_ref`), `data/integration/payments_ledger.csv`.

`results/quarantine.jsonl` ghi O-00141 tại `source_seq = 2` (`ingest_id: orders:0:816`, `Q01 / ACCURACY_MISMATCH`, trỏ `order_events.jsonl#L817`). Bản ghi có `amount_vnd = 261500` (số nguyên không âm), `status = paid` và `customer_id = C-0141` nên vượt Q04. Nhưng khi nối khóa `(O-00141, 2)` với `data/integration/payments_ledger.csv`, sổ cái chỉ ghi 261000 — lệch 500 VND. Validity chỉ kiểm tra kiểu và miền giá trị nội tại nên không bắt được số đúng định dạng nhưng sai nghiệp vụ do lỗi tính tiền hoặc mất đồng bộ. Vì vậy hệ thật cần nguồn đối chứng độc lập ngoài pipeline: sổ cái/cổng thanh toán cho số tiền thực thu và snapshot OLTP tại đúng cutoff.

## R3 · Hợp đồng và RACI

Giải thích ba kết quả bằng reason trong JUnit. Đề xuất version, thời gian giữ song song hai cột và người duyệt khi đổi `status` sang `order_status`. Ghi một dòng RACI từ ownership, có đúng một A. Nếu làm S2, đối chiếu với datacontract-cli.

Nguồn số liệu: `results/ci/results.xml`, `results/ci/summary.json`, `contracts/ownership.yaml`.

`results/ci/summary.json` và `results/ci/results.xml` cho cả ba ca cùng thấy hai thay đổi `BREAKING` (`REMOVE status`, `ADD order_status` bắt buộc). `minor_rename` bị `BLOCK / BREAKING_REQUIRES_MAJOR` (`fixture_check: SKIPPED`) vì chỉ tăng `1.4.0 → 1.5.0`; `major_unapproved` bị `BLOCK / MISSING_CONSUMER_APPROVAL` vì `2.0.0` thiếu phê duyệt khớp `to_version` và SHA-256 tệp candidate ở registry base; chỉ `major_approved` đạt `PASS / MIGRATION_VERIFIED` nhờ đủ phê duyệt, bảng migration hợp lệ và fixture `orders_v2.jsonl` đạt schema. Khi đổi `status` → `order_status`, nên tách hai bước: phát hành minor `1.5.0` thêm cột tùy chọn, ghi song song ≥ 30 ngày, rồi xóa `status` ở major `2.0.0`. Bản major cần `orders_owner` quyết định và đủ ba consumer `revenue_dashboard`, `cancel_training_set`, `orders_agent` phê duyệt kèm digest. RACI từ `contracts/ownership.yaml`: `orders_owner (A)`, `orders_steward (R)`, `platform_custodian (R)`, `privacy_officer (C)`, ba consumer (C) — đúng một `A`.

## R4 · Lineage và độ phủ

Nêu run ID thật của `normalize_orders` và đường tới `serving.orders_agent/order_status`. Coverage 2/3 cho phép kết luận gì về view và cần sự kiện nào để xác nhận?

Nguồn số liệu: `results/lineage/deck/events.jsonl`, `results/lineage/deck/impact.json`, `results/lineage/full/impact.json`.

Trong `results/lineage/deck/events.jsonl`, run thật của `normalize_orders` là `7924f02e-8cad-5692-bb04-7b3993fccb16`, khớp `_ol_run_id` trên Silver và gắn facet `version = delta:14` cho input `bronze.order_events`. Đường cấp cột là `source.orders/status → bronze.order_events/after.status → silver.orders/status → serving.orders_agent/order_status` (`results/lineage/deck/impact.json`). Với `coverage = 2/3`, view chỉ `CONFIRMED_IMPACT` khi truy từ Bronze, còn từ cột nguồn chỉ `POSSIBLE_IMPACT` vì thiếu chặng ingest. Cần đủ cặp `START`/`COMPLETE` của `ingest_orders` để `results/lineage/full/impact.json` đạt 3/3 và nâng view lên `CONFIRMED_IMPACT`.

## R5 · Quyền đọc và lưu giữ

Đối chiếu một allow và một deny theo request ID. Nêu một ca detector báo nhầm hoặc bỏ sót, hoặc ghi rõ kết quả quan sát nếu không có lỗi. Nhãn hợp đồng bảo vệ gì khi detector bỏ sót? Dựa trên Luật 91/2025/QH15 và Nghị định 356/2025/NĐ-CP, trường nào cần bảo vệ, view đáp ứng đến đâu và đề xuất giữ quarantine bao lâu? Dẫn điều khoản theo [LEGAL_NOTES](../docs/LEGAL_NOTES.md).

Nguồn số liệu: `results/audit.jsonl`, `results/access.json`, `results/pii.json` (`errors`), `docs/LEGAL_NOTES.md`.

`results/audit.jsonl` và `results/access.json`: `req-01` (`agent_north`, `orders_agent`, `NORTH`) nhận `ALLOW / ALLOW_REGION`, chạy đúng 1 truy vấn SQL gắn vùng từ principal, trả 1 dòng `O-1042` với `masked_email = n***@orders.invalid` và `delivery_note` che thành `[PHONE]`; `req-03` đòi đọc `SOUTH` nhận `DENY / REGION_DENIED` (như `req-05` đọc `silver.orders` nhận `DENY / RESOURCE_DENIED`) với 0 lượt SQL, 0 dòng. Detector trong `results/pii.json` đạt `tp = 78`, `fp = 0`, `fn = 0` (`precision = recall = 1.0`, `errors: []`) nhờ lookaround loại mã đơn `ORD-...`, hotline `1900 6868` và kiểm tra mã tỉnh CCCD, nhưng regex vẫn có thể bỏ sót họ tên, địa chỉ hoặc số viết bằng chữ. Khi bỏ sót, nhãn `classification: restricted` trong `contracts/customers.odcs.yaml`, mặc định `restricted` khi thiếu nhãn và projection cố định của view là lớp bảo vệ cấu trúc độc lập với detector. Theo Luật 91/2025/QH15 (Điều 2 khoản 1 & 11, Điều 3 khoản 2–4, Điều 14 khoản 1 & 3) và Nghị định 356/2025/NĐ-CP (Điều 3 khoản 1, 7, 11; Điều 9 khoản 2 điểm b–c; [LEGAL_NOTES](../docs/LEGAL_NOTES.md)), cần bảo vệ `full_name`, `email`, `phone`, `national_id`, `customer_id`; view đã lọc vùng theo PDP, bỏ cột PII thô, che `email` và redaction ghi chú, nhưng `order_id` và `masked_email` vẫn liên kết lại được nên chưa khử nhận dạng tuyệt đối (Điều 2 khoản 11). Đề xuất giữ quarantine tối đa 30 ngày (Điều 3 khoản 4, Điều 14 Luật 91/2025/QH15; Điều 9 khoản 2 Nghị định 356/2025/NĐ-CP; retention S14), xóa sớm khi hết mục đích và chỉ kéo dài khi có `legal_hold` ghi lý do cùng người phê duyệt.
