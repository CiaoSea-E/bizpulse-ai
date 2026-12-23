# Báo Cáo Kiểm Định Dữ Liệu & Bộ Benchmark Text-to-SQL (BizPulse AI)

## 1. Tổng Quan Quy Mô Cơ Sở Dữ Liệu
- **Tổng số bản ghi trên 5 bảng nghiệp vụ:** **10,000 bản ghi**
- **Số thuật ngữ nghiệp vụ (`business_glossary`):** **5 thuật ngữ**

| Bảng dữ liệu | Số bản ghi thực tế | Trạng thái |
| :--- | :---: | :---: |
| `customers` | 1,000 | ✅ Đạt chuẩn |
| `products` | 200 | ✅ Đạt chuẩn |
| `inventory` | 200 | ✅ Đạt chuẩn |
| `orders` | 3,000 | ✅ Đạt chuẩn |
| `order_items` | 5,600 | ✅ Đạt chuẩn |
| `business_glossary` | 5 | ✅ Đạt chuẩn |

---

## 2. Thống Kê Phân Bố Dữ Liệu Nghiệp Vụ

### 2.1 Phân khúc Khách hàng (`customers`)
| Phân khúc | Số lượng |
| :--- | :---: |
| Regular | 581 |
| New | 238 |
| VIP | 181 |

### 2.2 Thành phố (`customers`)
| Thành phố | Số lượng |
| :--- | :---: |
| TP. Hồ Chí Minh | 348 |
| Hà Nội | 297 |
| Đà Nẵng | 107 |
| Hải Phòng | 84 |
| Cần Thơ | 64 |
| Bình Dương | 52 |
| Đồng Nai | 48 |

### 2.3 Kênh bán hàng (`orders`)
| Kênh bán | Số đơn hàng |
| :--- | :---: |
| Shopee | 1,148 |
| TikTok Shop | 810 |
| POS Cửa hàng | 451 |
| Lazada | 352 |
| Website | 239 |

### 2.4 Trạng thái đơn hàng (`orders`) & Tồn kho (`inventory`)
| Trạng thái đơn hàng | Số đơn hàng |
| :--- | :---: |
| completed | 2,342 |
| processing | 244 |
| cancelled | 234 |
| returned | 180 |

- **Số mặt hàng sắp hết hàng (`stock_quantity <= reorder_point`):** **32 / 200** sản phẩm.

---

## 3. Kiểm Tra Toàn Vẹn & Làm Sạch Dữ Liệu (Data Integrity)

| Tiêu chí kiểm tra | Số lỗi phát hiện | Kết quả |
| :--- | :---: | :---: |
| `null_customers` | 0 | ✅ PASS |
| `null_products` | 0 | ✅ PASS |
| `null_orders` | 0 | ✅ PASS |
| `null_order_items` | 0 | ✅ PASS |
| `negative_prices_or_qty` | 0 | ✅ PASS |
| `duplicate_emails` | 0 | ✅ PASS |
| `duplicate_phones` | 0 | ✅ PASS |
| `duplicate_skus` | 0 | ✅ PASS |
| `duplicate_order_codes` | 0 | ✅ PASS |
| `arithmetic_mismatch` | 0 | ✅ PASS |

---

## 4. Mẫu Dữ Liệu Khách Hàng Tiếng Việt (5 Dòng Đầu Tiên)

| ID | Họ và tên | Email | Số điện thoại | Phân khúc | Thành phố |
| :---: | :--- | :--- | :--- | :---: | :--- |
| 1 | Phạm Trung Kiên | `trungkien.pham85@gmail.com` | `0787078673` | VIP | Hà Nội |
| 2 | Đinh Ánh Nguyệt | `dinh.anhnguyet99@gmail.com` | `0399886237` | Regular | Cần Thơ |
| 3 | Ngô Tuấn Kiệt | `ntkiet00@gmail.com` | `0946022674` | New | TP. Hồ Chí Minh |
| 4 | Dương Thanh Tâm | `duong.thanhtam93@gmail.com` | `0831166941` | VIP | Hà Nội |
| 5 | Lê Diệu Linh | `dieulinh_le266@gmail.com` | `0363514944` | Regular | Đà Nẵng |

---

## 5. Tổng Kết Bộ Dữ Liệu Text-to-SQL Gắn Nhãn (80 Câu Hỏi)
- **Tổng số mẫu:** **80 câu hỏi** (0% trùng lặp giữa 3 tập `Few_Shot_15`, `Dev_Val_15`, `Test_50`).
- **Số câu chứa dữ liệu cá nhân (`contains_pii = true`):** **2 câu** (thuộc nhóm `Test_50`).
- **Kết quả chạy kiểm thử thực tế trên PostgreSQL (`bizpulse_readonly`):** **72/72 (100.00%)** câu `valid_sql` thực thi thành công, không lỗi cú pháp và trả về dữ liệu hợp lệ.

### Phân bố theo Độ khó (Difficulty)
| split       |   Easy |   Edge_Case |   Hard |   Medium |
|:------------|-------:|------------:|-------:|---------:|
| Dev_Val_15  |      4 |           2 |      4 |        5 |
| Few_Shot_15 |      5 |           0 |      4 |        6 |
| Test_50     |     15 |           8 |     12 |       15 |

### Phân bố theo Ý định (Intent Type)
| split       |   ambiguous |   out_of_scope |   unsafe_sql |   valid_sql |
|:------------|------------:|---------------:|-------------:|------------:|
| Dev_Val_15  |           1 |              0 |            1 |          13 |
| Few_Shot_15 |           0 |              0 |            0 |          15 |
| Test_50     |           2 |              2 |            2 |          44 |
