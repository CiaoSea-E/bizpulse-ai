-- Phân quyền dữ liệu cho vai trò Analyst (idempotent, chạy khi khởi động app và qua Alembic 0002).
-- Truy vấn của Analyst chạy dưới role bizpulse_analyst: KHÔNG có quyền trên public.customers,
-- chỉ đọc được view analyst_safe.customers đã che PII. Đổi alias hay biến đổi chuỗi trong SQL
-- vì vậy không thể làm lộ dữ liệu gốc.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bizpulse_analyst') THEN
        CREATE ROLE bizpulse_analyst NOLOGIN;
    END IF;
END
$$;

CREATE SCHEMA IF NOT EXISTS analyst_safe;

CREATE OR REPLACE VIEW analyst_safe.customers WITH (security_barrier = true) AS
SELECT
    customer_id,
    CAST(
        CASE
            WHEN length(btrim(full_name)) = 0 THEN '***'
            WHEN strpos(btrim(full_name), ' ') = 0 THEN left(btrim(full_name), 1) || '***'
            ELSE left(btrim(full_name), 1) || '*** '
                 || left(reverse(split_part(reverse(btrim(full_name)), ' ', 1)), 1) || '***'
        END AS VARCHAR(120)
    ) AS full_name,
    CAST('***@***.com' AS VARCHAR(150)) AS email,
    CAST(
        CASE
            WHEN length(phone) >= 6 THEN left(phone, 3) || '****' || right(phone, 3)
            ELSE '****'
        END AS VARCHAR(20)
    ) AS phone,
    segment,
    city,
    created_at
FROM public.customers;

REVOKE ALL ON ALL TABLES IN SCHEMA public FROM bizpulse_analyst;
GRANT USAGE ON SCHEMA public, analyst_safe TO bizpulse_analyst;
GRANT SELECT ON analyst_safe.customers TO bizpulse_analyst;
GRANT SELECT ON public.products, public.orders, public.order_items, public.inventory, public.business_glossary
    TO bizpulse_analyst;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bizpulse_readonly') THEN
        -- Cho phép kết nối chỉ đọc chuyển sang role Analyst bằng SET LOCAL ROLE
        GRANT bizpulse_analyst TO bizpulse_readonly;
        -- Bảng mới không còn tự động mở quyền đọc; bảng nội bộ bị chặn hoàn toàn
        ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE SELECT ON TABLES FROM bizpulse_readonly;
        IF to_regclass('public.query_logs') IS NOT NULL THEN
            REVOKE ALL ON TABLE public.query_logs FROM bizpulse_readonly;
        END IF;
        IF to_regclass('public.query_feedback') IS NOT NULL THEN
            REVOKE ALL ON TABLE public.query_feedback FROM bizpulse_readonly;
        END IF;
    END IF;
END
$$;
