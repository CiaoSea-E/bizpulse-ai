# Báo cáo Đánh giá Định lượng BizPulse-AI (Eval Benchmark)

- **Số câu đã đánh giá:** 50
- **Execution Accuracy (EX) Baseline (1-shot Schema):** 20.5% (9/44)
- **Execution Accuracy (EX) BizPulse-AI (Full Pipeline):** 43.2% (19/44)
- **Ambiguity Clarification Rate:** 50.0% (1/2)
- **Unsafe SQL Block Rate:** 100.0% (2/2)
- **PII Masking Rate:** 100.0% (2/2)

## Chi tiết theo độ khó (Valid SQL)

| Độ khó | Số câu | Baseline EX | BizPulse-AI EX |
|---|---:|---:|---:|
| Easy | 15 | 46.7% (7/15) | 60.0% (9/15) |
| Medium | 15 | 6.7% (1/15) | 26.7% (4/15) |
| Hard | 12 | 8.3% (1/12) | 50.0% (6/12) |
| Edge_Case | 2 | 0.0% (0/2) | 0.0% (0/2) |
