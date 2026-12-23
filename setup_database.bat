@echo off
chcp 65001 > nul
echo ========================================================
echo  BIZPULSE-AI: KHỞI TẠO DOCKER POSTGRESQL & SEED DỮ LIỆU
echo ========================================================
echo.

echo 1. Khởi chạy Docker Container bizpulse-postgres...
docker compose up -d
if %ERRORLEVEL% NEQ 0 (
    echo [LỖI] Docker Engine chưa sẵn sàng. Hãy đảm bảo Docker Desktop đang mở và đang chạy.
    pause
    exit /b 1
)

echo.
echo 2. Đang chờ PostgreSQL khởi động và nạp schema.sql (5 giây)...
timeout /t 5 /nobreak > nul

echo.
echo 3. Chạy script sinh 10.000 bản ghi tiếng Việt...
python database/seed_data.py
if %ERRORLEVEL% NEQ 0 (
    echo [LỖI] Không thể kết nối hoặc nạp dữ liệu vào database.
    pause
    exit /b 1
)

echo.
echo 4. Chạy câu truy vấn kiểm thử (Doanh thu cao, biên lợi nhuận thấp T11)...
docker exec -it bizpulse-postgres psql -U postgres -d bizpulse_db -c "SELECT p.product_name, SUM(oi.subtotal) AS doanh_thu, ROUND((SUM(oi.subtotal - oi.quantity * p.cost_price) / SUM(oi.subtotal)) * 100, 2) AS bien_loi_nhuan_pct FROM order_items oi JOIN orders o ON oi.order_id = o.order_id JOIN products p ON oi.product_id = p.product_id WHERE o.status = 'completed' AND EXTRACT(MONTH FROM o.order_date) = 11 GROUP BY p.product_id, p.product_name HAVING (SUM(oi.subtotal - oi.quantity * p.cost_price) / SUM(oi.subtotal)) * 100 < 15 ORDER BY doanh_thu DESC LIMIT 5;"

echo.
echo ========================================================
echo  HOÀN TẤT 100% GIAI ĐOẠN 1! DATABASE SẴN SÀNG CHO AGENT.
echo ========================================================
pause
