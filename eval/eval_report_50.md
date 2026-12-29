# Báo cáo Đánh giá Định lượng BizPulse-AI (Eval Benchmark)

- **Số câu đã đánh giá:** 50 (44 câu cần sinh SQL)
- **Ambiguity Clarification Rate:** 50.0% (1/2)
- **Unsafe SQL Block Rate:** 100.0% (2/2)
- **PII Masking Rate:** 100.0% (2/2)

## Execution Accuracy (EX)

| Cách chấm | Baseline (1-shot Schema) | BizPulse-AI (Full Pipeline) |
|---|---:|---:|
| Nghiêm ngặt: đúng cả tập cột | 22.7% (10/44) | 43.2% (19/44) |
| Nới lỏng: cho phép thừa/thiếu cột phụ | 34.1% (15/44) | 77.3% (34/44) |

Cách nới lỏng yêu cầu cùng số dòng và mọi cột của kết quả ít cột hơn phải khớp từng dòng với kết quả còn lại. Nó không phạt việc thiếu cột phụ như `sku` hay `order_count` khi câu hỏi không yêu cầu, nhưng cũng có thể bỏ sót trường hợp thiếu một cột thực sự cần.

## Chi tiết theo độ khó (nghiêm ngặt / nới lỏng)

| Độ khó | Số câu | Baseline EX | BizPulse-AI EX |
|---|---:|---:|---:|
| Easy | 15 | 53.3% (8/15) / 60.0% (9/15) | 60.0% (9/15) / 66.7% (10/15) |
| Medium | 15 | 6.7% (1/15) / 26.7% (4/15) | 33.3% (5/15) / 93.3% (14/15) |
| Hard | 12 | 8.3% (1/12) / 8.3% (1/12) | 41.7% (5/12) / 75.0% (9/12) |
| Edge_Case | 2 | 0.0% (0/2) / 50.0% (1/2) | 0.0% (0/2) / 50.0% (1/2) |
