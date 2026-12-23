import os
import random
import unicodedata
from datetime import datetime, timedelta
import psycopg2
from psycopg2.extras import execute_values
from faker import Faker
from dotenv import load_dotenv

load_dotenv()

fake = Faker("vi_VN")
Faker.seed(42)
random.seed(42)

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://postgres:postgres@localhost:5432/bizpulse_db"
)

SURNAMES = [
    "Nguyễn", "Trần", "Lê", "Phạm", "Hoàng", "Huỳnh", "Phan", "Vũ", "Võ", "Đặng",
    "Bùi", "Đỗ", "Hồ", "Ngô", "Dương", "Lý", "Đinh", "Trịnh", "Tạ", "Mai"
]

MALE_NAMES = [
    "Minh Quân", "Đức Anh", "Hoàng Nam", "Gia Huy", "Tuấn Kiệt", "Quốc Bảo",
    "Thành Đạt", "Anh Dũng", "Trung Kiên", "Nhật Minh", "Hải Đăng", "Quang Vinh",
    "Thanh Tùng", "Xuân Trường", "Hữu Phước", "Khánh Duy", "Bảo Long", "Việt Hoàng",
    "Minh Khôi", "Đình Phong", "Công Minh", "Trọng Nghĩa", "Mạnh Hùng", "Tiến Đạt",
    "Ngọc Sơn", "Anh Tuấn", "Phúc Thịnh", "Thái Sơn", "Văn Hậu", "Chí Công"
]

FEMALE_NAMES = [
    "Ngọc Anh", "Minh Thư", "Thùy Dương", "Khánh Linh", "Phương Thảo", "Lan Hương",
    "Thanh Hằng", "Thu Trang", "Bảo Ngọc", "Quỳnh Chi", "Hoài Thương", "Hồng Nhung",
    "Yến Nhi", "Tú Anh", "Thảo Vy", "Mai Phương", "Gia Hân", "Ánh Nguyệt",
    "Thanh Trúc", "Mỹ Linh", "Thùy Linh", "Kiều Oanh", "Hạnh Nguyên", "Ngọc Bích",
    "Phương Anh", "Minh Châu", "Tường Vi", "Diệu Linh", "Hải Yến", "Thanh Tâm"
]

EMAIL_DOMAINS = ["gmail.com", "outlook.com", "icloud.com", "yahoo.com.vn", "hotmail.com"]
EMAIL_DOMAIN_WEIGHTS = [0.72, 0.10, 0.08, 0.06, 0.04]

VN_PHONE_PREFIXES = [
    "090", "091", "093", "094", "096", "097", "098",
    "032", "033", "034", "035", "036", "037", "038", "039",
    "070", "076", "077", "078", "079",
    "081", "082", "083", "084", "085", "086", "088", "089"
]


def strip_vietnamese_diacritics(text: str) -> str:
    text = text.replace("đ", "d").replace("Đ", "D")
    normalized = unicodedata.normalize("NFD", text)
    stripped = "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn")
    return stripped.lower()


def generate_realistic_email(full_name: str, used_emails: set) -> str:
    parts = strip_vietnamese_diacritics(full_name).split()
    surname = parts[0]
    middle = parts[1] if len(parts) > 2 else ""
    given = parts[-1]
    given_full = f"{middle}{given}"
    initials = "".join(p[0] for p in parts[:-1])

    for attempt in range(20):
        domain = random.choices(EMAIL_DOMAINS, weights=EMAIL_DOMAIN_WEIGHTS)[0]
        birth_2d = f"{random.randint(82, 99) if random.random() < 0.7 else random.randint(0, 5):02d}"
        num_3d = f"{random.randint(100, 999)}"
        pattern = random.randint(1, 4)

        if pattern == 1:
            local = f"{given_full}.{surname}{birth_2d}"
        elif pattern == 2:
            local = f"{surname}.{given_full}{birth_2d}"
        elif pattern == 3:
            local = f"{given_full}_{surname}{num_3d}"
        else:
            local = f"{initials}{given}{birth_2d}"

        if attempt > 0:
            local = f"{local}{random.randint(1, 99)}"

        email = f"{local}@{domain}"
        if email not in used_emails:
            used_emails.add(email)
            return email

    fallback = f"{given_full}.{surname}.{random.randint(1000, 9999)}@gmail.com"
    used_emails.add(fallback)
    return fallback


def generate_realistic_phone(used_phones: set) -> str:
    while True:
        prefix = random.choice(VN_PHONE_PREFIXES)
        suffix = f"{random.randint(0, 9999999):07d}"
        phone = f"{prefix}{suffix}"
        if phone not in used_phones:
            used_phones.add(phone)
            return phone

CITIES = [
    "Hà Nội", "TP. Hồ Chí Minh", "Đà Nẵng",
    "Hải Phòng", "Cần Thơ", "Bình Dương", "Đồng Nai"
]

CATEGORIES = {
    "Phụ kiện công nghệ": [
        "Tai nghe Bluetooth Pro X", "Sạc nhanh GaN 65W", "Cáp sạc Type-C bọc dù",
        "Chuột không dây Silent", "Bàn phím cơ mini 75%", "Pin sạc dự phòng 20000mAh",
        "Giá đỡ laptop hợp kim nhôm", "Loa Bluetooth chống nước", "Hub chuyển đổi USB-C 7-in-1",
        "Webcam Full HD 1080p"
    ],
    "Gia dụng thông minh": [
        "Bình giữ nhiệt inox 900ml", "Đèn bàn LED chống cận", "Máy xay sinh tố cầm tay",
        "Cân điện tử sức khỏe", "Máy tạo độ ẩm mini", "Quạt tích điện để bàn",
        "Nồi chiên không dầu 5L", "Máy hút bụi cầm tay không dây", "Ấm đun siêu tốc thủy tinh",
        "Hộp cơm giữ nhiệt văn phòng"
    ],
    "Thời trang & Phụ kiện": [
        "Balo laptop chống thấm 15.6 inch", "Áo thun cotton basic", "Ví da nam tối giản",
        "Túi đeo chéo vải Canvas", "Kính mát phân cực UV400", "Mũ lưỡi trai thể thao",
        "Thắt lưng da khóa tự động", "Tất cổ ngắn kháng khuẩn (Set 5)", "Áo khoác gió chống nắng",
        "Túi đựng phụ kiện du lịch"
    ],
    "Chăm sóc cá nhân": [
        "Bàn chải điện sóng âm", "Máy tăm nước cầm tay", "Sữa rửa mặt dịu nhẹ 150ml",
        "Kem chống nắng phổ rộng 50ml", "Nước tẩy trang làm sạch sâu", "Máy sấy tóc ion âm",
        "Xịt khoáng cấp ẩm", "Dầu gội thảo dược phục hồi", "Sáp vuốt tóc giữ nếp",
        "Bộ dụng cụ chăm sóc móng"
    ],
    "Thiết bị văn phòng": [
        "Sổ tay bìa da A5", "Bút ký kim loại cao cấp", "Kệ đựng tài liệu 3 ngăn",
        "Bảng ghi chú từ tính để bàn", "Đèn kẹp màn hình chống chói", "Tấm lót chuột cỡ lớn",
        "Hộp đựng bút đa năng", "Giá đỡ điện thoại xoay 360", "Máy tính cầm tay văn phòng",
        "Bộ kẹp giấy & ghim màu"
    ]
}

CHANNELS = ["Shopee", "TikTok Shop", "Lazada", "POS Cửa hàng", "Website"]
WAREHOUSES = ["Kho Hà Nội", "Kho TP.HCM", "Kho Đà Nẵng"]
BASE_DATE = datetime(2026, 11, 21, 18, 0, 0)


def seed_database():
    conn = psycopg2.connect(DATABASE_URL)
    cur = conn.cursor()

    print("0. Làm sạch dữ liệu cũ (TRUNCATE RESTART IDENTITY CASCADE)...")
    cur.execute(
        "TRUNCATE TABLE order_items, orders, inventory, products, customers, business_glossary RESTART IDENTITY CASCADE;"
    )

    print("1. Đang tạo 1.000 khách hàng mô phỏng...")
    customers_data = []
    used_emails = set()
    used_phones = set()
    for _ in range(1, 1001):
        surname = random.choice(SURNAMES)
        given_middle = random.choice(MALE_NAMES if random.random() < 0.48 else FEMALE_NAMES)
        full_name = f"{surname} {given_middle}"
        email = generate_realistic_email(full_name, used_emails)
        phone = generate_realistic_phone(used_phones)
        segment = random.choices(["VIP", "Regular", "New"], weights=[0.18, 0.57, 0.25])[0]
        city = random.choices(CITIES, weights=[0.32, 0.35, 0.10, 0.07, 0.06, 0.05, 0.05])[0]
        created_at = BASE_DATE - timedelta(days=random.randint(10, 365))
        customers_data.append((full_name, email, phone, segment, city, created_at))

    execute_values(
        cur,
        """
        INSERT INTO customers (full_name, email, phone, segment, city, created_at)
        VALUES %s
        """,
        customers_data
    )

    print("2. Đang tạo 200 sản phẩm...")
    products_data = []
    idx = 1
    for category, base_names in CATEGORIES.items():
        for name in base_names:
            for variant in ["Bản Tiêu Chuẩn", "Bản Pro", "Bản Lite", "Bản 2026"]:
                sku = f"SKU-{idx:04d}"
                product_name = f"{name} ({variant})" if idx > 1 else "Tai nghe Bluetooth Pro X"
                cost_price = round(random.randint(80, 900) * 1000, -3)
                # Biên lợi nhuận niêm yết phổ biến 30% - 55%
                margin_multiplier = random.uniform(1.35, 1.65)
                unit_price = round(cost_price * margin_multiplier, -3)
                created_at = BASE_DATE - timedelta(days=random.randint(60, 400))
                products_data.append((sku, product_name, category, cost_price, unit_price, True, created_at))
                idx += 1

    execute_values(
        cur,
        """
        INSERT INTO products (sku, product_name, category, cost_price, unit_price, is_active, created_at)
        VALUES %s
        """,
        products_data
    )

    # Lấy lại map giá vốn & giá bán sản phẩm
    cur.execute("SELECT product_id, cost_price, unit_price FROM products ORDER BY product_id")
    product_rows = cur.fetchall()
    product_price_map = {r[0]: (float(r[1]), float(r[2])) for r in product_rows}

    print("3. Đang tạo 200 bản ghi tồn kho...")
    inventory_data = []
    for pid, _, _ in product_rows:
        warehouse = random.choice(WAREHOUSES)
        reorder_point = random.choice([15, 20, 30, 50])
        # ~18% sản phẩm rơi vào diện sắp hết hàng (dưới ngưỡng reorder_point)
        if random.random() < 0.18:
            stock_qty = random.randint(0, reorder_point - 1)
        else:
            stock_qty = random.randint(reorder_point + 5, 280)
        last_restocked = BASE_DATE - timedelta(days=random.randint(1, 90))
        inventory_data.append((pid, warehouse, stock_qty, reorder_point, last_restocked, BASE_DATE))

    execute_values(
        cur,
        """
        INSERT INTO inventory (product_id, warehouse_location, stock_quantity, reorder_point, last_restocked_at, updated_at)
        VALUES %s
        """,
        inventory_data
    )

    print("4. Đang tạo 3.000 đơn hàng và 5.600 chi tiết đơn hàng (tổng 10.000 bản ghi)...")
    # Phân bổ chính xác 5.600 order_items trên 3.000 orders (2.600 đơn có 2 dòng, 400 đơn có 1 dòng)
    item_counts = [2] * 2600 + [1] * 400
    random.shuffle(item_counts)

    orders_data = []
    order_items_buffer = []

    for order_idx in range(1, 3001):
        order_code = f"ORD-2026-{order_idx:05d}"
        customer_id = random.randint(1, 1000)
        # Dữ liệu tập trung nhiều vào tháng 10 và tháng 11/2026
        days_ago = random.choices(
            [random.randint(0, 20), random.randint(21, 51), random.randint(52, 120)],
            weights=[0.42, 0.36, 0.22]
        )[0]
        order_date = BASE_DATE - timedelta(days=days_ago, hours=random.randint(0, 23), minutes=random.randint(0, 59))
        channel = random.choices(CHANNELS, weights=[0.38, 0.27, 0.12, 0.15, 0.08])[0]
        status = random.choices(
            ["completed", "processing", "cancelled", "returned"],
            weights=[0.78, 0.08, 0.08, 0.06]
        )[0]

        n_items = item_counts[order_idx - 1]
        chosen_pids = random.sample(range(1, 201), n_items)
        # Cài đặt sản phẩm ID=1 (Tai nghe Bluetooth Pro X) xuất hiện thường xuyên với chiết khấu sâu ~22%
        if order_idx % 12 == 0 and 1 not in chosen_pids:
            chosen_pids[0] = 1

        order_gross = 0.0
        order_discount = 0.0
        order_total = 0.0

        for pid in chosen_pids:
            cost_p, unit_p = product_price_map[pid]
            qty = random.randint(1, 4)
            if pid == 1:
                discount_rate = round(random.uniform(20.0, 25.0), 2)
            else:
                discount_rate = random.choices([0.0, 5.0, 10.0, 15.0], weights=[0.45, 0.25, 0.20, 0.10])[0]

            gross = unit_p * qty
            disc_val = round(gross * (discount_rate / 100.0), 2)
            subtotal = round(gross - disc_val, 2)

            order_gross += gross
            order_discount += disc_val
            order_total += subtotal

            order_items_buffer.append((order_idx, pid, qty, unit_p, discount_rate, subtotal))

        orders_data.append((
            order_code, customer_id, order_date, channel, status,
            round(order_discount, 2), round(order_total, 2)
        ))

    execute_values(
        cur,
        """
        INSERT INTO orders (order_code, customer_id, order_date, channel, status, discount_amount, total_amount)
        VALUES %s
        """,
        orders_data
    )

    execute_values(
        cur,
        """
        INSERT INTO order_items (order_id, product_id, quantity, unit_price, discount_rate, subtotal)
        VALUES %s
        """,
        order_items_buffer
    )

    print("5. Đang nạp từ điển chỉ số SME mẫu...")
    glossary_data = [
        (
            "Doanh thu thuần (Net Revenue)",
            "Tổng giá trị thực nhận từ các đơn hàng đã hoàn tất sau khi trừ chiết khấu, không tính đơn hủy hoặc hoàn trả.",
            "SUM(orders.total_amount) WHERE orders.status = 'completed'"
        ),
        (
            "Lợi nhuận gộp (Gross Profit)",
            "Phần chênh lệch giữa doanh thu thực tế của từng dòng sản phẩm và tổng giá vốn hàng bán tương ứng.",
            "SUM(order_items.subtotal - (order_items.quantity * products.cost_price)) WHERE orders.status = 'completed'"
        ),
        (
            "Tỷ suất lợi nhuận gộp (Gross Margin %)",
            "Tỷ lệ phần trăm lợi nhuận gộp trên doanh thu thực tế của sản phẩm.",
            "ROUND((SUM(order_items.subtotal - order_items.quantity * products.cost_price) / NULLIF(SUM(order_items.subtotal), 0)) * 100, 2)"
        ),
        (
            "Sản phẩm sắp hết hàng (Low Stock)",
            "Các sản phẩm đang kinh doanh có số lượng tồn kho hiện tại nhỏ hơn hoặc bằng ngưỡng đặt hàng lại.",
            "inventory.stock_quantity <= inventory.reorder_point AND products.is_active = TRUE"
        ),
        (
            "Khách hàng VIP rời bỏ (Churned VIP)",
            "Khách hàng thuộc phân khúc VIP nhưng không có đơn hàng hoàn tất nào trong 30 ngày gần nhất.",
            "customers.segment = 'VIP' AND MAX(orders.order_date) < NOW() - INTERVAL '30 days'"
        )
    ]
    execute_values(
        cur,
        "INSERT INTO business_glossary (term, definition, sql_formula) VALUES %s",
        glossary_data
    )

    conn.commit()

    # Kiểm tra tổng số bản ghi trên 5 bảng nghiệp vụ
    tables = ["customers", "products", "inventory", "orders", "order_items"]
    total_rows = 0
    print("\n--- KẾT QUẢ KHỞI TẠO CƠ SỞ DỮ LIỆU ---")
    for tbl in tables:
        cur.execute(f"SELECT COUNT(*) FROM {tbl}")
        cnt = cur.fetchone()[0]
        total_rows += cnt
        print(f"  • Bảng {tbl:<14}: {cnt:>6,} bản ghi")
    print(f"  => TỔNG CỘNG 5 BẢNG : {total_rows:>6,} bản ghi")

    cur.close()
    conn.close()


if __name__ == "__main__":
    seed_database()
