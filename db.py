import aiosqlite

DB_PATH = "app.db"


async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
        CREATE TABLE IF NOT EXISTS users (
            telegram_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """)

        await db.execute("""
        CREATE TABLE IF NOT EXISTS plans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            volume_gb INTEGER NOT NULL,
            duration_days INTEGER NOT NULL,
            price INTEGER NOT NULL,
            is_test INTEGER NOT NULL DEFAULT 0
        )
        """)

        await db.execute("""
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            telegram_id INTEGER NOT NULL,
            plan_id INTEGER NOT NULL,
            service_id INTEGER,
            status TEXT NOT NULL DEFAULT 'pending',
            amount INTEGER NOT NULL,
            order_type TEXT NOT NULL DEFAULT 'buy',
            receipt_file_id TEXT,
            receipt_file_type TEXT,
            admin_id INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            reviewed_at TIMESTAMP
        )
        """)

        await db.execute("""
        CREATE TABLE IF NOT EXISTS services (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            telegram_id INTEGER NOT NULL,
            plan_id INTEGER NOT NULL,
            order_id INTEGER,
            xui_inbound_id INTEGER NOT NULL,
            xui_email TEXT NOT NULL UNIQUE,
            xui_uuid TEXT NOT NULL,
            xui_sub_id TEXT NOT NULL,
            sub_link TEXT NOT NULL,
            total_bytes INTEGER NOT NULL,
            expiry_ms INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'active',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """)

        try:
            await db.execute("ALTER TABLE orders ADD COLUMN service_id INTEGER")
        except aiosqlite.OperationalError:
            pass

        try:
            await db.execute("ALTER TABLE plans ADD COLUMN is_test INTEGER NOT NULL DEFAULT 0")
        except aiosqlite.OperationalError:
            pass

        await db.commit()


async def seed_plans():
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT COUNT(*) FROM plans")
        row = await cur.fetchone()

        if row[0] == 0:
            await db.executemany("""
            INSERT INTO plans (name, volume_gb, duration_days, price)
            VALUES (?, ?, ?, ?)
            """, [
                ("2Gb ", 2, 100, 950000),
                ("3Gb ", 3, 100, 1440000),
                ("4Gb ", 4, 100, 1800000),
                ("5Gb ", 5, 100, 2000000),
                ("8Gb ", 8, 100, 3200000),
                ("10Gb ", 10, 100, 4000000)
            ])
            await db.commit()


async def add_user(telegram_id: int, username: str | None, first_name: str | None):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
        INSERT INTO users (telegram_id, username, first_name)
        VALUES (?, ?, ?)
        ON CONFLICT(telegram_id) DO UPDATE SET
            username = excluded.username,
            first_name = excluded.first_name
        """, (telegram_id, username, first_name))
        await db.commit()


async def get_plans():
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
        SELECT id, name, volume_gb, duration_days, price
        FROM plans
        WHERE is_test = 0
        ORDER BY id
        """)
        return await cur.fetchall()


async def get_plan(plan_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
        SELECT id, name, volume_gb, duration_days, price
        FROM plans
        WHERE id = ?
        """, (plan_id,))
        return await cur.fetchone()


async def create_order(
    telegram_id: int,
    plan_id: int,
    amount: int,
    order_type: str = "buy",
    service_id: int | None = None,
):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
        INSERT INTO orders (
            telegram_id,
            plan_id,
            service_id,
            amount,
            order_type,
            status
        )
        VALUES (?, ?, ?, ?, ?, 'waiting_receipt')
        """, (telegram_id, plan_id, service_id, amount, order_type))

        await db.commit()
        return cur.lastrowid


async def save_order_receipt(
    order_id: int,
    receipt_file_id: str,
    receipt_file_type: str,
):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
        UPDATE orders
        SET
            receipt_file_id = ?,
            receipt_file_type = ?,
            status = 'waiting_admin'
        WHERE id = ?
        """, (receipt_file_id, receipt_file_type, order_id))

        await db.commit()


async def get_order(order_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
        SELECT
            orders.id,
            orders.telegram_id,
            orders.plan_id,
            orders.status,
            orders.amount,
            orders.order_type,
            orders.receipt_file_id,
            orders.receipt_file_type,
            orders.created_at,
            plans.name,
            plans.volume_gb,
            plans.duration_days,
            orders.service_id
        FROM orders
        JOIN plans ON plans.id = orders.plan_id
        WHERE orders.id = ?
        """, (order_id,))

        return await cur.fetchone()

async def update_order_status(order_id: int, status: str, admin_id: int | None = None):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
        UPDATE orders
        SET
            status = ?,
            admin_id = ?,
            reviewed_at = CURRENT_TIMESTAMP
        WHERE id = ?
        """, (status, admin_id, order_id))

        await db.commit()

async def add_service(
    telegram_id: int,
    plan_id: int,
    order_id: int | None,
    xui_inbound_id: int,
    xui_email: str,
    xui_uuid: str,
    xui_sub_id: str,
    sub_link: str,
    total_bytes: int,
    expiry_ms: int,
):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
        INSERT INTO services (
            telegram_id,
            plan_id,
            order_id,
            xui_inbound_id,
            xui_email,
            xui_uuid,
            xui_sub_id,
            sub_link,
            total_bytes,
            expiry_ms,
            status
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active')
        """, (
            telegram_id,
            plan_id,
            order_id,
            xui_inbound_id,
            xui_email,
            xui_uuid,
            xui_sub_id,
            sub_link,
            total_bytes,
            expiry_ms,
        ))

        await db.commit()
        return cur.lastrowid


async def get_user_services(telegram_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
        SELECT
            services.id,
            services.plan_id,
            plans.name,
            services.xui_email,
            services.xui_sub_id,
            services.sub_link,
            services.total_bytes,
            services.expiry_ms,
            services.status,
            services.created_at
        FROM services
        JOIN plans ON plans.id = services.plan_id
        WHERE services.telegram_id = ?
          AND services.status = 'active'
        ORDER BY services.id DESC
        """, (telegram_id,))

        return await cur.fetchall()

async def get_service(service_id: int, telegram_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
        SELECT
            services.id,
            services.telegram_id,
            services.plan_id,
            plans.name,
            services.order_id,
            services.xui_inbound_id,
            services.xui_email,
            services.xui_uuid,
            services.xui_sub_id,
            services.sub_link,
            services.total_bytes,
            services.expiry_ms,
            services.status,
            services.created_at
        FROM services
        JOIN plans ON plans.id = services.plan_id
        WHERE services.id = ?
          AND services.telegram_id = ?
        """, (service_id, telegram_id))

        return await cur.fetchone()


async def get_user_orders(telegram_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
        SELECT
            orders.id,
            plans.name,
            orders.amount,
            orders.status,
            orders.order_type,
            orders.created_at
        FROM orders
        JOIN plans ON plans.id = orders.plan_id
        WHERE orders.telegram_id = ?
        ORDER BY orders.id DESC
        """, (telegram_id,))

        return await cur.fetchall()
    
async def get_active_service(telegram_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
        SELECT
            id,
            plan_id,
            xui_inbound_id,
            xui_email,
            xui_uuid,
            xui_sub_id,
            sub_link,
            total_bytes,
            expiry_ms,
            status
        FROM services
        WHERE telegram_id = ?
          AND status = 'active'
        ORDER BY id DESC
        LIMIT 1
        """, (telegram_id,))

        return await cur.fetchone()

async def update_service_status(service_id: int, status: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
        UPDATE services
        SET status = ?
        WHERE id = ?
        """, (status, service_id))

        await db.commit()

async def update_service_limits(
    service_id: int,
    total_bytes: int,
    expiry_ms: int,
):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
        UPDATE services
        SET
            total_bytes = ?,
            expiry_ms = ?,
            status = 'active'
        WHERE id = ?
        """, (total_bytes, expiry_ms, service_id))

        await db.commit()

async def update_service_link_info(
    service_id: int,
    xui_uuid: str,
    xui_sub_id: str,
    sub_link: str,
):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
        UPDATE services
        SET
            xui_uuid = ?,
            xui_sub_id = ?,
            sub_link = ?
        WHERE id = ?
        """, (xui_uuid, xui_sub_id, sub_link, service_id))

        await db.commit()
    
async def get_active_service_emails():
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
        SELECT id, xui_email
        FROM services
        WHERE status = 'active'
        ORDER BY id
        """)
        return await cur.fetchall()


async def archive_deleted_service(service_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
        SELECT xui_email
        FROM services
        WHERE id = ?
        """, (service_id,))
        row = await cur.fetchone()

        if not row:
            return

        old_email = row[0]
        archived_email = f"{old_email}__deleted_{service_id}"

        await db.execute("""
        UPDATE services
        SET
            status = 'deleted_from_xui',
            xui_email = ?
        WHERE id = ?
        """, (archived_email, service_id))

        await db.commit()

async def archive_inactive_service_emails():
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
        SELECT id, xui_email, status
        FROM services
        WHERE status != 'active'
        """)
        rows = await cur.fetchall()

        for service_id, xui_email, status in rows:
            if "__archived_" in xui_email:
                continue

            archived_email = f"{xui_email}__archived_{service_id}"

            await db.execute("""
            UPDATE services
            SET xui_email = ?
            WHERE id = ?
            """, (archived_email, service_id))

        await db.commit()

async def get_or_create_test_plan(
    volume_mb: int,
    duration_days: int,
    price: int,
):
    name = f"اکانت تست {volume_mb}MB / {duration_days} روز"

    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
        SELECT id, name, volume_gb, duration_days, price
        FROM plans
        WHERE is_test = 1
        LIMIT 1
        """)
        row = await cur.fetchone()

        if row:
            return row

        cur = await db.execute("""
        INSERT INTO plans (
            name,
            volume_gb,
            duration_days,
            price,
            is_test
        )
        VALUES (?, ?, ?, ?, 1)
        """, (
            name,
            0,
            duration_days,
            price,
        ))

        await db.commit()

        plan_id = cur.lastrowid

        return (
            plan_id,
            name,
            0,
            duration_days,
            price,
        )
    
async def user_has_test_order(telegram_id: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
        SELECT 1
        FROM orders
        WHERE telegram_id = ?
          AND order_type = 'test'
          AND status IN (
              'waiting_receipt',
              'waiting_admin',
              'processing',
              'approved'
          )
        LIMIT 1
        """, (telegram_id,))

        row = await cur.fetchone()
        return row is not None
    
async def get_pending_orders(limit: int = 20):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
        SELECT
            orders.id,
            orders.telegram_id,
            users.username,
            users.first_name,
            plans.name,
            orders.amount,
            orders.order_type,
            orders.status,
            orders.created_at
        FROM orders
        JOIN plans ON plans.id = orders.plan_id
        LEFT JOIN users ON users.telegram_id = orders.telegram_id
        WHERE orders.status = 'waiting_admin'
        ORDER BY orders.id DESC
        LIMIT ?
        """, (limit,))

        return await cur.fetchall()


async def get_admin_stats():
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT COUNT(*) FROM users")
        users_count = (await cur.fetchone())[0]

        cur = await db.execute("SELECT COUNT(*) FROM services WHERE status = 'active'")
        active_services_count = (await cur.fetchone())[0]

        cur = await db.execute("""
        SELECT COUNT(*), COALESCE(SUM(amount), 0)
        FROM orders
        WHERE status = 'approved'
        """)
        approved_orders_count, total_sales = await cur.fetchone()

        cur = await db.execute("""
        SELECT COUNT(*)
        FROM orders
        WHERE status = 'waiting_admin'
        """)
        pending_orders_count = (await cur.fetchone())[0]

        cur = await db.execute("""
        SELECT COUNT(*)
        FROM orders
        WHERE order_type = 'test'
          AND status = 'approved'
        """)
        test_orders_count = (await cur.fetchone())[0]

        return {
            "users_count": users_count,
            "active_services_count": active_services_count,
            "approved_orders_count": approved_orders_count,
            "total_sales": total_sales,
            "pending_orders_count": pending_orders_count,
            "test_orders_count": test_orders_count,
        }
    
async def get_order_detail_for_admin(order_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
        SELECT
            orders.id,
            orders.telegram_id,
            users.username,
            users.first_name,
            orders.plan_id,
            plans.name,
            plans.volume_gb,
            plans.duration_days,
            orders.amount,
            orders.order_type,
            orders.status,
            orders.receipt_file_id,
            orders.receipt_file_type,
            orders.service_id,
            orders.created_at,
            orders.reviewed_at
        FROM orders
        JOIN plans ON plans.id = orders.plan_id
        LEFT JOIN users ON users.telegram_id = orders.telegram_id
        WHERE orders.id = ?
        """, (order_id,))

        return await cur.fetchone()
    

async def search_services_for_admin(query: str, limit: int = 20):
    query = query.strip()
    like_query = f"%{query}%"

    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
        SELECT
            services.id,
            services.telegram_id,
            users.username,
            users.first_name,
            plans.name,
            services.xui_email,
            services.xui_sub_id,
            services.sub_link,
            services.total_bytes,
            services.expiry_ms,
            services.status,
            services.created_at
        FROM services
        JOIN plans ON plans.id = services.plan_id
        LEFT JOIN users ON users.telegram_id = services.telegram_id
        WHERE
            services.xui_email LIKE ?
            OR services.xui_sub_id LIKE ?
            OR CAST(services.id AS TEXT) LIKE ?
            OR CAST(services.telegram_id AS TEXT) LIKE ?
            OR users.username LIKE ?
        ORDER BY services.id DESC
        LIMIT ?
        """, (
            like_query,
            like_query,
            like_query,
            like_query,
            like_query,
            limit,
        ))

        return await cur.fetchall()


async def get_service_detail_for_admin(service_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("""
        SELECT
            services.id,
            services.telegram_id,
            users.username,
            users.first_name,
            plans.name,
            services.xui_inbound_id,
            services.xui_email,
            services.xui_uuid,
            services.xui_sub_id,
            services.sub_link,
            services.total_bytes,
            services.expiry_ms,
            services.status,
            services.created_at
        FROM services
        JOIN plans ON plans.id = services.plan_id
        LEFT JOIN users ON users.telegram_id = services.telegram_id
        WHERE services.id = ?
        """, (service_id,))

        return await cur.fetchone()
    
async def delete_service_from_db(service_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
        DELETE FROM services
        WHERE id = ?
        """, (service_id,))

        await db.commit()