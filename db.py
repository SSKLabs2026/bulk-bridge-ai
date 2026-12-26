"""Dual-mode persistence (Supabase Postgres via DATABASE_URL, SQLite fallback locally/tests)."""

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
from datetime import date, timedelta
from pathlib import Path
from typing import Any

DB_PATH = Path(__file__).resolve().parent / "bulk_bridge.db"
_TABLES_WITHOUT_ID = {"sessions", "app_settings", "parts_catalog", "action_states", "company_action_states"}


def is_postgres(db_path: Path | None = None) -> bool:
    """Use Postgres when DATABASE_URL is configured and no explicit SQLite db_path override is passed."""
    if db_path is not None:
        return False
    url = (os.getenv("DATABASE_URL") or "").strip().lower()
    return url.startswith("postgres://") or url.startswith("postgresql://")


class _HybridRow(dict):
    """Dict row that also supports integer indexing (matches sqlite3.Row)."""

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


def _hybrid_row_factory(_cursor):
    def make_row(values):
        cols = [d.name for d in _cursor.description]
        return _HybridRow(zip(cols, values))
    return make_row


def _replace_qmarks_outside_quotes(sql: str) -> str:
    out: list[str] = []
    in_single = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_single and i + 1 < n and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_single = not in_single
        elif ch == "?" and not in_single:
            out.append("%s")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _translate_sql_for_pg(sql: str, allow_returning_id: bool = True) -> tuple[str, bool]:
    """Translate this app's SQLite SQL dialect cleanly to PostgreSQL."""
    raw = sql.strip().rstrip(";")
    if re.fullmatch(r"BEGIN\s+IMMEDIATE", raw, flags=re.IGNORECASE):
        return "", False

    translated = _replace_qmarks_outside_quotes(raw)
    translated = re.sub(r"\bMAX\s*\(\s*0\s*,", "GREATEST(0,", translated, flags=re.IGNORECASE)

    ignore_conflict = False
    if re.match(r"INSERT\s+OR\s+IGNORE\s+INTO\b", translated, flags=re.IGNORECASE):
        translated = re.sub(r"^INSERT\s+OR\s+IGNORE\s+INTO\b", "INSERT INTO", translated, count=1, flags=re.IGNORECASE)
        ignore_conflict = True
        if not re.search(r"\bON\s+CONFLICT\b", translated, flags=re.IGNORECASE):
            translated = f"{translated} ON CONFLICT DO NOTHING"

    expects_id = False
    if (
        allow_returning_id
        and not ignore_conflict
        and not re.search(r"\bRETURNING\b", translated, flags=re.IGNORECASE)
        and not re.search(r"\bON\s+CONFLICT\b", translated, flags=re.IGNORECASE)
    ):
        m = re.match(r"INSERT\s+INTO\s+(?:public\.)?(\w+)\b", translated, flags=re.IGNORECASE)
        if m and m.group(1).lower() not in _TABLES_WITHOUT_ID:
            translated = f"{translated} RETURNING id"
            expects_id = True

    return translated, expects_id


class _PgCursor:
    def __init__(self, raw_cursor, lastrowid: int | None = None):
        self._cur = raw_cursor
        self.lastrowid = lastrowid

    @property
    def rowcount(self) -> int:
        return self._cur.rowcount if self._cur is not None else 0

    def fetchone(self):
        return self._cur.fetchone() if self._cur is not None else None

    def fetchall(self):
        return self._cur.fetchall() if self._cur is not None else []


class _PgConn:
    """Thin sqlite3.Connection-compatible wrapper around psycopg v3."""

    def __init__(self, raw_conn):
        self._conn = raw_conn

    def execute(self, sql: str, params=()):
        pg_sql, expects_id = _translate_sql_for_pg(sql, allow_returning_id=True)
        if not pg_sql:
            return _PgCursor(None)
        cur = self._conn.cursor()
        cur.execute(pg_sql, tuple(params) if params else None)
        last_id = None
        if expects_id:
            row = cur.fetchone()
            if row is not None:
                last_id = row[0]
        return _PgCursor(cur, lastrowid=last_id)

    def executemany(self, sql: str, seq_of_params):
        pg_sql, _ = _translate_sql_for_pg(sql, allow_returning_id=False)
        if not pg_sql:
            return _PgCursor(None)
        cur = self._conn.cursor()
        cur.executemany(pg_sql, list(seq_of_params))
        return _PgCursor(cur)

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        self._conn.close()

DEMO_ACCOUNTS = [
    ("ananth@hebbal-ems.in", "ananth123", "Ananth EMS Pvt Ltd", "Hebbal", "Smart Metering & EMS", "company", "Ananth (Procurement)"),
    ("kaveri@hootagalli-ctrl.in", "kaveri123", "Kaveri Controls LLP", "Hootagalli", "Industrial Automation & IoT", "company", "Meera (Operations)"),
    ("autosense@belagola.in", "auto123", "Mysore AutoSense", "Belagola", "Automotive & HVAC Sensors", "company", "Karthik (Warehouse)"),
    ("chamundi@hootagalli.in", "chamundi123", "Chamundi Embedded", "Hootagalli", "Solar Power & Drones", "company", "Divya (Supply Chain)"),
    ("drives@belagola.in", "drives123", "Belagola Drives", "Belagola", "Motor Drives & Power Electronics", "company", "Suresh (Plant Head)"),
    ("demo@bulkbridge.in", "demo123", "All Mysuru Companies", "All Clusters", "Full Hub Demo Access", "demo", "Demo Judge Account"),
]


def hash_password(password: str, salt: str | None = None) -> tuple[str, str]:
    """Hash password with PBKDF2-HMAC-SHA256 and a random salt."""
    salt_hex = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), 100_000).hex()
    return digest, salt_hex


def verify_password(password: str, salt_hex: str, expected_hash: str) -> bool:
    digest, _ = hash_password(password, salt_hex)
    return hmac.compare_digest(digest, expected_hash)


def get_connection(db_path: Path | None = None):
    if is_postgres(db_path):
        import psycopg

        url = (os.getenv("DATABASE_URL") or "").strip()
        if "sslmode=" not in url.lower() and "localhost" not in url.lower() and "127.0.0.1" not in url:
            sep = "&" if "?" in url else "?"
            url = f"{url}{sep}sslmode=require"
        raw = psycopg.connect(
            url,
            row_factory=_hybrid_row_factory,
            prepare_threshold=None,
            connect_timeout=15,
        )
        return _PgConn(raw)

    if db_path is None and os.getenv("VERCEL") == "1":
        raise RuntimeError(
            "DATABASE_URL is not configured on Vercel. Add your Supabase Postgres connection URI in Vercel -> Project Settings -> Environment Variables and redeploy."
        )

    conn = sqlite3.connect(str(db_path or DB_PATH), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def _table_columns(conn, table: str) -> set[str]:
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _ensure_column(conn, table: str, column: str, ddl: str) -> bool:
    """Add a column safely if missing. Returns True if the column was newly added."""
    if column not in _table_columns(conn, table):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
        return True
    return False


def _init_postgres_db(conn: _PgConn) -> None:
    """Verify Postgres schema exists and seed idempotently if empty (fast warm path)."""
    try:
        has_settings = conn.execute("SELECT COUNT(*) FROM public.app_settings").fetchone()[0]
        has_users = conn.execute("SELECT COUNT(*) FROM public.users").fetchone()[0]
        has_inv = conn.execute("SELECT COUNT(*) FROM public.inventory_items").fetchone()[0]
        if has_settings > 0 and has_users > 0 and has_inv > 0:
            return
    except Exception:
        conn.rollback()

    existing_inv = conn.execute("SELECT COUNT(*) FROM public.inventory_items").fetchone()[0]
    if existing_inv == 0:
        _seed_core_data(conn)
    _seed_extended_demo_data(conn)
    _seed_users(conn)
    _seed_normalized_intelligence(conn)
    conn.commit()


def init_db(db_path: Path | None = None) -> None:
    """Create missing tables, apply additive migrations, and seed demo rows safely."""
    conn = get_connection(db_path)
    try:
        if is_postgres(db_path):
            _init_postgres_db(conn)
            return

        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS inventory_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                part_code TEXT NOT NULL,
                part_name TEXT NOT NULL,
                category TEXT NOT NULL,
                company TEXT NOT NULL,
                industrial_area TEXT NOT NULL,
                supplier_name TEXT NOT NULL,
                project_name TEXT NOT NULL DEFAULT 'General Stock',
                quantity INTEGER NOT NULL CHECK(quantity >= 0),
                unit_price REAL NOT NULL CHECK(unit_price > 0),
                days_idle INTEGER NOT NULL CHECK(days_idle >= 0),
                lifecycle_status TEXT NOT NULL DEFAULT 'Active',
                listed_on_market INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS marketplace_listings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                inventory_item_id INTEGER,
                part_code TEXT NOT NULL,
                part_name TEXT NOT NULL,
                category TEXT NOT NULL,
                seller_company TEXT NOT NULL,
                industrial_area TEXT NOT NULL,
                qty_available INTEGER NOT NULL CHECK(qty_available >= 0),
                original_unit_price REAL NOT NULL CHECK(original_unit_price > 0),
                ask_unit_price REAL NOT NULL CHECK(ask_unit_price > 0),
                condition_note TEXT NOT NULL DEFAULT 'Factory Sealed Reel',
                status TEXT NOT NULL DEFAULT 'Active',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (inventory_item_id) REFERENCES inventory_items(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS marketplace_orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                listing_id INTEGER NOT NULL,
                buyer_company TEXT NOT NULL,
                qty INTEGER NOT NULL CHECK(qty > 0),
                unit_price REAL NOT NULL CHECK(unit_price > 0),
                original_unit_price REAL NOT NULL CHECK(original_unit_price > 0),
                total_amount REAL NOT NULL CHECK(total_amount > 0),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (listing_id) REFERENCES marketplace_listings(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS suppliers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                city TEXT NOT NULL,
                total_orders INTEGER NOT NULL,
                on_time_orders INTEGER NOT NULL,
                defect_rate_pct REAL NOT NULL,
                avg_delay_days REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS marketplace_quotes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                listing_id INTEGER NOT NULL,
                buyer_company TEXT NOT NULL,
                qty INTEGER NOT NULL CHECK(qty > 0),
                offered_unit_price REAL NOT NULL CHECK(offered_unit_price > 0),
                counter_unit_price REAL,
                status TEXT NOT NULL DEFAULT 'Requested',
                message TEXT NOT NULL DEFAULT '',
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (listing_id) REFERENCES marketplace_listings(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS supplier_deliveries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                supplier_id INTEGER NOT NULL,
                po_ref TEXT NOT NULL,
                expected_date TEXT NOT NULL,
                delivered_date TEXT NOT NULL,
                delay_days REAL NOT NULL DEFAULT 0,
                qty_ordered INTEGER NOT NULL CHECK(qty_ordered > 0),
                qty_defective INTEGER NOT NULL DEFAULT 0 CHECK(qty_defective >= 0),
                notes TEXT NOT NULL DEFAULT '',
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (supplier_id) REFERENCES suppliers(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS monthly_usage (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                part_code TEXT NOT NULL,
                month TEXT NOT NULL,
                qty_used INTEGER NOT NULL CHECK(qty_used >= 0),
                is_demo INTEGER NOT NULL DEFAULT 0,
                UNIQUE(part_code, month)
            );

            CREATE TABLE IF NOT EXISTS change_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type TEXT NOT NULL,
                project_name TEXT NOT NULL,
                reason TEXT NOT NULL,
                affected_part_codes TEXT NOT NULL DEFAULT '',
                replacement_part_code TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'Open',
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS procurement_plans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                part_code TEXT NOT NULL,
                source_type TEXT NOT NULL,
                source_name TEXT NOT NULL,
                qty INTEGER NOT NULL CHECK(qty > 0),
                est_unit_price REAL NOT NULL CHECK(est_unit_price > 0),
                total_cost REAL NOT NULL CHECK(total_cost > 0),
                est_savings REAL NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'Draft',
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS action_states (
                action_key TEXT PRIMARY KEY,
                status TEXT NOT NULL DEFAULT 'open',
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                severity TEXT NOT NULL DEFAULT 'info',
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                target_page TEXT NOT NULL DEFAULT 'overview',
                is_read INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS ai_chat_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                content TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'template',
                actions_json TEXT NOT NULL DEFAULT '[]',
                company_name TEXT NOT NULL DEFAULT 'ALL',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                salt TEXT NOT NULL,
                company_name TEXT NOT NULL,
                industrial_area TEXT NOT NULL,
                sector TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('company', 'demo')) DEFAULT 'company',
                display_name TEXT NOT NULL,
                is_demo INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS companies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                industrial_area TEXT NOT NULL,
                sector TEXT NOT NULL,
                company_type TEXT NOT NULL CHECK(company_type IN ('manufacturer', 'buyer', 'partner')) DEFAULT 'manufacturer',
                contact_email TEXT NOT NULL DEFAULT '',
                has_login INTEGER NOT NULL DEFAULT 0,
                is_demo INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS parts_catalog (
                part_code TEXT PRIMARY KEY,
                part_name TEXT NOT NULL,
                category TEXT NOT NULL,
                unit_weight_grams REAL NOT NULL DEFAULT 4.0,
                default_unit_cost REAL NOT NULL DEFAULT 100.0,
                lifecycle_status TEXT NOT NULL DEFAULT 'Active',
                stop_production_date TEXT,
                shelf_life_days INTEGER NOT NULL DEFAULT 365,
                is_demo INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS projects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_name TEXT NOT NULL UNIQUE,
                company_name TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('Active', 'Revised', 'Cancelled')) DEFAULT 'Active',
                is_demo INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS bom_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id INTEGER NOT NULL,
                part_code TEXT NOT NULL,
                qty_per_unit INTEGER NOT NULL DEFAULT 1,
                total_required_qty INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'Active',
                is_demo INTEGER NOT NULL DEFAULT 1,
                UNIQUE(project_id, part_code),
                FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS purchase_orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                po_ref TEXT NOT NULL UNIQUE,
                supplier_id INTEGER NOT NULL,
                company_name TEXT NOT NULL,
                part_code TEXT NOT NULL,
                qty_ordered INTEGER NOT NULL CHECK(qty_ordered > 0),
                unit_cost REAL NOT NULL CHECK(unit_cost > 0),
                order_date TEXT NOT NULL,
                expected_date TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('Open', 'Delivered', 'Delayed')) DEFAULT 'Delivered',
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (supplier_id) REFERENCES suppliers(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS stock_transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                inventory_item_id INTEGER,
                part_code TEXT NOT NULL,
                company_name TEXT NOT NULL,
                tx_type TEXT NOT NULL CHECK(tx_type IN ('PURCHASE', 'CONSUMPTION', 'LISTED', 'SALE', 'CANCEL_RESTORE', 'ADJUSTMENT', 'DELIVERY')),
                qty_delta INTEGER NOT NULL,
                unit_price REAL NOT NULL DEFAULT 0,
                total_value REAL NOT NULL DEFAULT 0,
                ref_type TEXT NOT NULL DEFAULT '',
                ref_id TEXT NOT NULL DEFAULT '',
                event_date TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                is_demo INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (inventory_item_id) REFERENCES inventory_items(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS company_action_states (
                company_name TEXT NOT NULL,
                action_key TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'open',
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (company_name, action_key)
            );
            """
        )

        # Additive migrations (never drop or overwrite user data)
        added_inv_demo = _ensure_column(conn, "inventory_items", "is_demo", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "inventory_items", "shelf_life_date", "TEXT")
        _ensure_column(conn, "inventory_items", "eol_date", "TEXT")
        _ensure_column(conn, "inventory_items", "unit_weight_grams", "REAL")
        _ensure_column(conn, "inventory_items", "lead_time_days", "INTEGER NOT NULL DEFAULT 14")
        _ensure_column(conn, "inventory_items", "min_buffer_days", "INTEGER NOT NULL DEFAULT 30")
        _ensure_column(conn, "inventory_items", "radar_decision", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "inventory_items", "reuse_notes", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "inventory_items", "purchase_date", "TEXT")
        _ensure_column(conn, "inventory_items", "last_used_date", "TEXT")
        _ensure_column(conn, "inventory_items", "stop_production_date", "TEXT")
        _ensure_column(conn, "inventory_items", "company_id", "INTEGER")
        _ensure_column(conn, "inventory_items", "supplier_id", "INTEGER")
        _ensure_column(conn, "ai_chat_messages", "company_name", "TEXT NOT NULL DEFAULT 'ALL'")
        _ensure_column(conn, "notifications", "company_name", "TEXT NOT NULL DEFAULT 'ALL'")
        _ensure_column(conn, "change_events", "company_name", "TEXT NOT NULL DEFAULT 'ALL'")
        _ensure_column(conn, "procurement_plans", "company_name", "TEXT NOT NULL DEFAULT 'ALL'")
        _ensure_column(conn, "monthly_usage", "company_name", "TEXT NOT NULL DEFAULT 'ALL'")
        _ensure_column(conn, "supplier_deliveries", "po_id", "INTEGER")
        _ensure_column(conn, "supplier_deliveries", "part_code", "TEXT")

        added_lst_demo = _ensure_column(conn, "marketplace_listings", "is_demo", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "marketplace_listings", "updated_at", "TEXT")

        added_ord_demo = _ensure_column(conn, "marketplace_orders", "is_demo", "INTEGER NOT NULL DEFAULT 0")
        added_ord_status = _ensure_column(conn, "marketplace_orders", "status", "TEXT NOT NULL DEFAULT 'Confirmed'")
        _ensure_column(conn, "marketplace_orders", "order_type", "TEXT NOT NULL DEFAULT 'Direct Buy'")
        _ensure_column(conn, "marketplace_orders", "stock_deducted", "INTEGER NOT NULL DEFAULT 1")
        _ensure_column(conn, "marketplace_orders", "notes", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "marketplace_orders", "updated_at", "TEXT")

        added_sup_demo = _ensure_column(conn, "suppliers", "is_demo", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "suppliers", "categories", "TEXT NOT NULL DEFAULT 'Microcontroller,Sensor'")
        _ensure_column(conn, "suppliers", "lead_time_days", "INTEGER NOT NULL DEFAULT 10")
        _ensure_column(conn, "suppliers", "contact_email", "TEXT NOT NULL DEFAULT ''")

        existing_inv = conn.execute("SELECT COUNT(*) FROM inventory_items").fetchone()[0]
        if existing_inv == 0:
            _seed_core_data(conn)
        else:
            if added_inv_demo:
                conn.execute("UPDATE inventory_items SET is_demo = 1")
            if added_lst_demo:
                conn.execute("UPDATE marketplace_listings SET is_demo = 1")
            if added_ord_demo:
                conn.execute("UPDATE marketplace_orders SET is_demo = 1")
            if added_ord_status:
                conn.execute("UPDATE marketplace_orders SET status = 'Delivered' WHERE id = 1")
            if added_sup_demo:
                conn.execute("UPDATE suppliers SET is_demo = 1")

        _seed_extended_demo_data(conn)
        _seed_users(conn)
        _seed_normalized_intelligence(conn)
        conn.commit()
    finally:
        conn.close()


def _seed_core_data(conn: sqlite3.Connection) -> None:
    """Seed Mysore ESDM hub baseline records for a fresh DB."""
    suppliers = [
        ("Mouser India", "Bengaluru", 48, 45, 0.4, 0.8, 1, "Microcontroller,Sensor,RF & Wireless,Analog IC", 6, "orders@mouser-demo.in"),
        ("Element14 ESDM", "Bengaluru", 36, 31, 0.9, 2.1, 1, "Microcontroller,Storage,Power IC", 8, "sales@element14-demo.in"),
        ("Deccan Microtech", "Mysore - Hebbal", 28, 25, 1.2, 1.5, 1, "Power IC,Sensor,Analog IC", 4, "desk@deccan-demo.in"),
        ("Kaveri PCB Works", "Mysore - Belagola", 22, 14, 3.6, 6.2, 1, "PCB", 16, "ops@kaveripcb-demo.in"),
        ("GlobalSemi Direct", "Chennai", 30, 19, 2.8, 7.5, 1, "Microcontroller,RF & Wireless,Storage", 18, "supply@globalsemi-demo.in"),
    ]
    conn.executemany(
        """
        INSERT INTO suppliers (
            name, city, total_orders, on_time_orders, defect_rate_pct, avg_delay_days,
            is_demo, categories, lead_time_days, contact_email
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        suppliers,
    )

    inventory = [
        ("STM32F407VGT6", "STM32F407 32-bit ARM Cortex-M4 MCU", "Microcontroller", "Ananth EMS Pvt Ltd", "Hebbal", "GlobalSemi Direct", "Smart-Meter Gateway Rev B", 1200, 750.0, 135, "NRND", 1, 1),
        ("QUECTEL-BG95-M3", "Quectel BG95 NB-IoT / LTE-M Module", "RF & Wireless", "Ananth EMS Pvt Ltd", "Hebbal", "Mouser India", "Smart-Meter Gateway Rev B", 400, 1500.0, 110, "Active", 1, 1),
        ("ESP32-WROOM-32E", "ESP32 Dual-Core Wi-Fi/BLE Module (16MB)", "Microcontroller", "Kaveri Controls LLP", "Hootagalli", "Element14 ESDM", "Industrial Telemetry Node", 950, 310.0, 22, "Active", 0, 1),
        ("BME280-BOSCH", "Bosch BME280 Temp/Humidity/Pressure Sensor", "Sensor", "Mysore AutoSense", "Belagola", "Mouser India", "HVAC Controller v3", 1500, 265.0, 74, "Active", 1, 1),
        ("PCB-SMGW-4L-R2", "4-Layer Smart-Meter Gateway Bare PCB", "PCB", "Ananth EMS Pvt Ltd", "Hebbal", "Kaveri PCB Works", "Smart-Meter Gateway Rev B", 800, 420.0, 165, "EOL", 0, 1),
        ("LM2596S-5.0", "TI LM2596 3A Step-Down Voltage Regulator", "Power IC", "Chamundi Embedded", "Hootagalli", "Deccan Microtech", "Solar Pump Controller", 2200, 68.0, 18, "Active", 0, 1),
        ("PIC18F4520-I/PT", "Microchip PIC18F4520 TQFP-44 MCU", "Microcontroller", "Belagola Drives", "Belagola", "GlobalSemi Direct", "Legacy Motor Drive v1", 600, 490.0, 210, "EOL", 1, 1),
        ("ADS1115IDGSR", "16-bit I2C 4-Channel ADC IC", "Analog IC", "Kaveri Controls LLP", "Hootagalli", "Mouser India", "Smart Grid Logger", 700, 290.0, 58, "Active", 0, 1),
        ("SSD-IND-128G", "Industrial Grade 128GB M.2 SATA SSD", "Storage", "Hebbal Vision Systems", "Hebbal", "Element14 ESDM", "Edge Inspection Camera", 85, 3200.0, 92, "NRND", 0, 1),
        ("MPU6050-TDK", "6-Axis IMU Accelerometer + Gyro Sensor", "Sensor", "Chamundi Embedded", "Hootagalli", "Deccan Microtech", "Drone Stabilizer Kit", 1100, 155.0, 15, "Active", 0, 1),
    ]
    conn.executemany(
        """
        INSERT INTO inventory_items (
            part_code, part_name, category, company, industrial_area,
            supplier_name, project_name, quantity, unit_price, days_idle,
            lifecycle_status, listed_on_market, is_demo
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        inventory,
    )

    listings = [
        (1, "STM32F407VGT6", "STM32F407 32-bit ARM Cortex-M4 MCU", "Microcontroller", "Ananth EMS Pvt Ltd", "Hebbal", 900, 750.0, 525.0, "Original tray, ESD sealed", "Active", 1),
        (2, "QUECTEL-BG95-M3", "Quectel BG95 NB-IoT / LTE-M Module", "RF & Wireless", "Ananth EMS Pvt Ltd", "Hebbal", 300, 1500.0, 1200.0, "Factory tape & reel", "Active", 1),
        (4, "BME280-BOSCH", "Bosch BME280 Temp/Humidity/Pressure Sensor", "Sensor", "Mysore AutoSense", "Belagola", 1000, 265.0, 233.0, "Unopened moisture-barrier bag", "Active", 1),
        (7, "PIC18F4520-I/PT", "Microchip PIC18F4520 TQFP-44 MCU", "Microcontroller", "Belagola Drives", "Belagola", 450, 490.0, 294.0, "Unused surplus batch (2024)", "Active", 1),
    ]
    conn.executemany(
        """
        INSERT INTO marketplace_listings (
            inventory_item_id, part_code, part_name, category,
            seller_company, industrial_area, qty_available,
            original_unit_price, ask_unit_price, condition_note, status, is_demo
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        listings,
    )

    conn.execute(
        """
        INSERT INTO marketplace_orders (
            listing_id, buyer_company, qty, unit_price, original_unit_price, total_amount,
            status, order_type, stock_deducted, is_demo, notes
        ) VALUES (?, ?, ?, ?, ?, ?, 'Delivered', 'Direct Buy', 1, 1, 'Demo baseline order')
        """,
        (1, "Hootagalli IoT Labs", 200, 525.0, 750.0, 105000.0),
    )


def _seed_extended_demo_data(conn: sqlite3.Connection) -> None:
    """Idempotently fill new columns/tables with clearly marked Mysore demo data."""
    today = date.today()

    supplier_meta = {
        "Mouser India": ("Microcontroller,Sensor,RF & Wireless,Analog IC", 6, "orders@mouser-demo.in"),
        "Element14 ESDM": ("Microcontroller,Storage,Power IC", 8, "sales@element14-demo.in"),
        "Deccan Microtech": ("Power IC,Sensor,Analog IC", 4, "desk@deccan-demo.in"),
        "Kaveri PCB Works": ("PCB", 16, "ops@kaveripcb-demo.in"),
        "GlobalSemi Direct": ("Microcontroller,RF & Wireless,Storage", 18, "supply@globalsemi-demo.in"),
    }
    for name, (cats, lead, email) in supplier_meta.items():
        conn.execute(
            "UPDATE suppliers SET categories = ?, lead_time_days = ?, contact_email = ? WHERE name = ? AND contact_email = ''",
            (cats, lead, email, name),
        )

    item_meta = {
        "STM32F407VGT6": ((today + timedelta(days=240)).isoformat(), (today + timedelta(days=55)).isoformat(), 4.5, 18),
        "QUECTEL-BG95-M3": ((today + timedelta(days=180)).isoformat(), (today + timedelta(days=140)).isoformat(), 12.0, 21),
        "ESP32-WROOM-32E": ((today + timedelta(days=360)).isoformat(), None, 6.2, 10),
        "BME280-BOSCH": ((today + timedelta(days=82)).isoformat(), None, 1.8, 12),
        "PCB-SMGW-4L-R2": ((today + timedelta(days=22)).isoformat(), (today - timedelta(days=10)).isoformat(), 48.0, 16),
        "LM2596S-5.0": ((today + timedelta(days=400)).isoformat(), None, 3.0, 7),
        "PIC18F4520-I/PT": ((today + timedelta(days=45)).isoformat(), (today + timedelta(days=18)).isoformat(), 3.8, 22),
        "ADS1115IDGSR": ((today + timedelta(days=190)).isoformat(), None, 2.2, 12),
        "SSD-IND-128G": ((today + timedelta(days=52)).isoformat(), (today + timedelta(days=75)).isoformat(), 18.0, 15),
        "MPU6050-TDK": ((today + timedelta(days=320)).isoformat(), None, 1.5, 8),
    }
    for code, (shelf, eol, wt, lead) in item_meta.items():
        conn.execute(
            """
            UPDATE inventory_items
            SET shelf_life_date = COALESCE(shelf_life_date, ?),
                eol_date = COALESCE(eol_date, ?),
                unit_weight_grams = COALESCE(unit_weight_grams, ?),
                lead_time_days = CASE WHEN lead_time_days = 14 THEN ? ELSE lead_time_days END,
                stop_production_date = COALESCE(stop_production_date, ?)
            WHERE part_code = ? AND is_demo = 1
            """,
            (shelf, eol, wt, lead, eol, code),
        )

    # Backfill purchase_date and last_used_date safely on demo rows only when missing
    demo_rows = conn.execute(
        "SELECT id, days_idle FROM inventory_items WHERE is_demo = 1 AND (purchase_date IS NULL OR last_used_date IS NULL)"
    ).fetchall()
    for row in demo_rows:
        idle = max(0, int(row["days_idle"]))
        last_used = (today - timedelta(days=idle)).isoformat()
        purchased = (today - timedelta(days=idle + 60)).isoformat()
        conn.execute(
            "UPDATE inventory_items SET purchase_date = COALESCE(purchase_date, ?), last_used_date = COALESCE(last_used_date, ?) WHERE id = ?",
            (purchased, last_used, row["id"]),
        )

    if conn.execute("SELECT COUNT(*) FROM monthly_usage").fetchone()[0] == 0:
        months = []
        y, m = today.year, today.month
        for i in range(6, 0, -1):
            mm = m - i
            yy = y
            while mm <= 0:
                mm += 12
                yy -= 1
            months.append(f"{yy:04d}-{mm:02d}")

        usage_profiles = {
            "STM32F407VGT6": [180, 165, 130, 95, 70, 55],
            "QUECTEL-BG95-M3": [75, 70, 62, 58, 45, 38],
            "ESP32-WROOM-32E": [240, 265, 290, 320, 350, 385],
            "BME280-BOSCH": [160, 155, 150, 142, 138, 130],
            "PCB-SMGW-4L-R2": [90, 80, 40, 10, 0, 0],
            "LM2596S-5.0": [480, 510, 530, 560, 590, 620],
            "PIC18F4520-I/PT": [60, 55, 42, 35, 25, 20],
            "ADS1115IDGSR": [110, 118, 125, 120, 132, 140],
            "SSD-IND-128G": [20, 22, 24, 28, 30, 34],
            "MPU6050-TDK": [250, 260, 280, 295, 320, 350],
        }
        rows = [(code, mo, qty, 1) for code, seq in usage_profiles.items() for mo, qty in zip(months, seq)]
        conn.executemany(
            "INSERT OR IGNORE INTO monthly_usage (part_code, month, qty_used, is_demo) VALUES (?, ?, ?, ?)",
            rows,
        )

    if conn.execute("SELECT COUNT(*) FROM marketplace_quotes").fetchone()[0] == 0:
        l_map = {r["part_code"]: r["id"] for r in conn.execute("SELECT id, part_code FROM marketplace_listings").fetchall()}
        sample_quotes = []
        if "STM32F407VGT6" in l_map:
            sample_quotes.append(
                (l_map["STM32F407VGT6"], "Mysore Robotics Lab", 250, 460.0, 495.0, "Countered", "Can collect from Hebbal this week if ₹495/unit works.", 1)
            )
        if "QUECTEL-BG95-M3" in l_map:
            sample_quotes.append(
                (l_map["QUECTEL-BG95-M3"], "Belagola Telematics", 120, 1080.0, None, "Requested", "Evaluating for pilot solar gateway batch.", 1)
            )
        if sample_quotes:
            conn.executemany(
                """
                INSERT INTO marketplace_quotes (
                    listing_id, buyer_company, qty, offered_unit_price,
                    counter_unit_price, status, message, is_demo
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                sample_quotes,
            )

    if conn.execute("SELECT COUNT(*) FROM supplier_deliveries").fetchone()[0] == 0:
        s_map = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM suppliers").fetchall()}
        deliveries = []
        for name, po, exp_off, del_off, qty, defects, note in [
            ("Mouser India", "PO-2026-104", -25, -25, 400, 1, "On-time ESD reel"),
            ("Deccan Microtech", "PO-2026-109", -18, -17, 1000, 8, "Minor 1d courier delay"),
            ("Kaveri PCB Works", "PO-2026-112", -20, -13, 300, 11, "Solder mask rework delayed 7d"),
            ("GlobalSemi Direct", "PO-2026-115", -14, -6, 500, 14, "Customs hold at Chennai port"),
            ("Element14 ESDM", "PO-2026-119", -10, -8, 250, 2, "2-day stock split delay"),
        ]:
            if name in s_map:
                exp_d = (today + timedelta(days=exp_off)).isoformat()
                del_d = (today + timedelta(days=del_off)).isoformat()
                delay = max(0, del_off - exp_off)
                deliveries.append((s_map[name], po, exp_d, del_d, delay, qty, defects, note, 1))
        if deliveries:
            conn.executemany(
                """
                INSERT INTO supplier_deliveries (
                    supplier_id, po_ref, expected_date, delivered_date,
                    delay_days, qty_ordered, qty_defective, notes, is_demo
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                deliveries,
            )

    if conn.execute("SELECT COUNT(*) FROM change_events").fetchone()[0] == 0:
        conn.execute(
            """
            INSERT INTO change_events (
                event_type, project_name, reason, affected_part_codes,
                replacement_part_code, notes, status, is_demo
            ) VALUES (?, ?, ?, ?, ?, ?, 'Open', 1)
            """,
            (
                "Design Change",
                "Smart-Meter Gateway Rev B",
                "Client migrated gateway MCU to ESP32-S3 + new PCB revision",
                "STM32F407VGT6,QUECTEL-BG95-M3,PCB-SMGW-4L-R2",
                "ESP32-WROOM-32E",
                "Ananth's Hebbal case study: ₹18L+ specialized stock affected.",
            ),
        )

    if conn.execute("SELECT COUNT(*) FROM notifications").fetchone()[0] == 0:
        conn.executemany(
            "INSERT INTO notifications (severity, title, message, target_page, is_read) VALUES (?, ?, ?, ?, 0)",
            [
                ("critical", "EOL alert: PCB-SMGW-4L-R2", "Bare PCB batch is past EOL date and within 30 days of shelf-life limit.", "radar"),
                ("warning", "Pending quote request", "Belagola Telematics requested 120 units of QUECTEL-BG95-M3 at ₹1,080/unit.", "marketplace"),
                ("warning", "Supplier delay risk", "GlobalSemi Direct & Kaveri PCB Works are flagged Delay Risk (<68/100).", "suppliers"),
                ("info", "Demo dataset active", "Preloaded Mysore ESDM records are marked Demo and stay preserved across updates.", "overview"),
            ],
        )


def _seed_users(conn: sqlite3.Connection) -> None:
    """Seed 5 unique Mysuru electronics manufacturers + 1 full-access demo ID idempotently."""
    for email, raw_pw, company, area, sector, role, display in DEMO_ACCOUNTS:
        exists = conn.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone()
        if not exists:
            pw_hash, salt = hash_password(raw_pw)
            conn.execute(
                """
                INSERT INTO users (email, password_hash, salt, company_name, industrial_area, sector, role, display_name, is_demo)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (email, pw_hash, salt, company, area, sector, role, display),
            )


def recompute_supplier_aggregates(conn: sqlite3.Connection, supplier_id: int | None = None) -> None:
    """Derive suppliers aggregate columns strictly from actual supplier_deliveries rows."""
    ids = (
        [supplier_id]
        if supplier_id is not None
        else [r["id"] for r in conn.execute("SELECT id FROM suppliers").fetchall()]
    )
    for sid in ids:
        rows = conn.execute(
            "SELECT delay_days, qty_ordered, qty_defective FROM supplier_deliveries WHERE supplier_id = ?",
            (sid,),
        ).fetchall()
        if not rows:
            continue
        n = len(rows)
        on_time = sum(1 for r in rows if float(r["delay_days"] or 0) <= 0)
        total_qty = sum(int(r["qty_ordered"] or 0) for r in rows) or 1
        total_def = sum(int(r["qty_defective"] or 0) for r in rows)
        defect_pct = round((total_def / total_qty) * 100.0, 2)
        avg_delay = round(sum(max(0.0, float(r["delay_days"] or 0)) for r in rows) / n, 2)
        conn.execute(
            """
            UPDATE suppliers
            SET total_orders = ?, on_time_orders = ?, defect_rate_pct = ?, avg_delay_days = ?
            WHERE id = ?
            """,
            (n, on_time, defect_pct, avg_delay, sid),
        )


def _seed_normalized_intelligence(conn: sqlite3.Connection) -> None:
    """Populate normalized master & ledger tables idempotently without deleting existing data."""
    today = date.today()

    # 1. App settings (single source of truth for carrying cost & scrap rates)
    defaults = [
        ("annual_carrying_rate", "0.20", "Annual carrying cost rate applied to Slow + Dead stock only (20%)."),
        ("scrap_recovery_rate", "0.25", "Baseline liquidation/scrap recovery ratio (25%)."),
    ]
    conn.executemany(
        "INSERT OR IGNORE INTO app_settings (key, value, description) VALUES (?, ?, ?)",
        defaults,
    )

    # 2. Companies master table (login manufacturers + partner/buyer firms = ZERO orphans)
    company_seeds = [
        ("Ananth EMS Pvt Ltd", "Hebbal", "Smart Metering & EMS", "manufacturer", "ananth@hebbal-ems.in", 1),
        ("Kaveri Controls LLP", "Hootagalli", "Industrial Automation & IoT", "manufacturer", "kaveri@hootagalli-ctrl.in", 1),
        ("Mysore AutoSense", "Belagola", "Automotive & HVAC Sensors", "manufacturer", "autosense@belagola.in", 1),
        ("Chamundi Embedded", "Hootagalli", "Solar Power & Drones", "manufacturer", "chamundi@hootagalli.in", 1),
        ("Belagola Drives", "Belagola", "Motor Drives & Power Electronics", "manufacturer", "drives@belagola.in", 1),
        ("Hebbal Vision Systems", "Hebbal", "Machine Vision & Cameras", "partner", "vision@hebbal-demo.in", 0),
        ("Hootagalli IoT Labs", "Hootagalli", "IoT Product Startup", "buyer", "buy@hootagalli-iot.in", 0),
        ("Mysore Robotics Lab", "Hebbal", "Robotics & Prototyping", "buyer", "lab@mysorerobotics.in", 0),
        ("Belagola Telematics", "Belagola", "Solar & Fleet Telematics", "buyer", "ops@belagolatelematics.in", 0),
    ]
    conn.executemany(
        """
        INSERT OR IGNORE INTO companies (name, industrial_area, sector, company_type, contact_email, has_login, is_demo)
        VALUES (?, ?, ?, ?, ?, ?, 1)
        """,
        company_seeds,
    )
    # Also ensure any custom company already in inventory/orders/quotes exists in companies
    for src_sql in (
        "SELECT DISTINCT company AS n, industrial_area AS a FROM inventory_items",
        "SELECT DISTINCT seller_company AS n, industrial_area AS a FROM marketplace_listings",
        "SELECT DISTINCT buyer_company AS n, 'Hebbal' AS a FROM marketplace_orders",
        "SELECT DISTINCT buyer_company AS n, 'Hebbal' AS a FROM marketplace_quotes",
    ):
        for r in conn.execute(src_sql).fetchall():
            conn.execute(
                "INSERT OR IGNORE INTO companies (name, industrial_area, sector, company_type, is_demo) VALUES (?, ?, 'Electronics MSME', 'partner', 1)",
                (r["n"], r["a"] or "Hebbal"),
            )

    # Backfill company_id and supplier_id FKs on inventory_items
    conn.execute("UPDATE inventory_items SET company_id = (SELECT id FROM companies WHERE companies.name = inventory_items.company) WHERE company_id IS NULL")
    conn.execute("UPDATE inventory_items SET supplier_id = (SELECT id FROM suppliers WHERE suppliers.name = inventory_items.supplier_name) WHERE supplier_id IS NULL")

    # 3. Parts catalog master from inventory_items
    for r in conn.execute("SELECT * FROM inventory_items").fetchall():
        conn.execute(
            """
            INSERT OR IGNORE INTO parts_catalog (
                part_code, part_name, category, unit_weight_grams, default_unit_cost,
                lifecycle_status, stop_production_date, shelf_life_days, is_demo
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 365, ?)
            """,
            (
                r["part_code"], r["part_name"], r["category"], r["unit_weight_grams"] or 4.0,
                r["unit_price"], r["lifecycle_status"], r["stop_production_date"] or r["eol_date"], r["is_demo"],
            ),
        )

    # 4. Projects & BOM items from inventory_items + change_events
    changed_projects = {r["project_name"]: r["event_type"] for r in conn.execute("SELECT project_name, event_type FROM change_events").fetchall()}
    for r in conn.execute("SELECT project_name, company, part_code, quantity, is_demo FROM inventory_items").fetchall():
        ev_t = changed_projects.get(r["project_name"])
        p_status = "Cancelled" if ev_t == "Order Cancelled" else ("Revised" if ev_t == "Design Change" else "Active")
        conn.execute(
            "INSERT OR IGNORE INTO projects (project_name, company_name, status, is_demo) VALUES (?, ?, ?, ?)",
            (r["project_name"], r["company"], p_status, r["is_demo"]),
        )
        proj_id = conn.execute("SELECT id FROM projects WHERE project_name = ?", (r["project_name"],)).fetchone()["id"]
        conn.execute(
            "INSERT OR IGNORE INTO bom_items (project_id, part_code, qty_per_unit, total_required_qty, status, is_demo) VALUES (?, ?, 1, ?, ?, ?)",
            (proj_id, r["part_code"], r["quantity"], p_status, r["is_demo"]),
        )

    # 5. Scoped company_name backfill on existing demo rows (only where still 'ALL')
    conn.execute(
        """
        UPDATE change_events
        SET company_name = COALESCE((SELECT company FROM inventory_items WHERE inventory_items.project_name = change_events.project_name LIMIT 1), 'ALL')
        WHERE company_name = 'ALL'
        """
    )
    conn.execute(
        """
        UPDATE monthly_usage
        SET company_name = COALESCE((SELECT company FROM inventory_items WHERE inventory_items.part_code = monthly_usage.part_code LIMIT 1), 'ALL')
        WHERE company_name = 'ALL'
        """
    )
    notif_scopes = [
        ("%PCB-SMGW-4L-R2%", "Ananth EMS Pvt Ltd"),
        ("%QUECTEL-BG95-M3%", "Ananth EMS Pvt Ltd"),
    ]
    for pattern, comp in notif_scopes:
        conn.execute("UPDATE notifications SET company_name = ? WHERE title || ' ' || message LIKE ? AND company_name = 'ALL'", (comp, pattern))

    # 6. Historical purchase_orders & matched supplier_deliveries so supplier scores are 100% derived!
    if conn.execute("SELECT COUNT(*) FROM purchase_orders").fetchone()[0] == 0:
        s_map = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM suppliers").fetchall()}
        inv_by_sup: dict[str, list[dict]] = {}
        for r in conn.execute("SELECT * FROM inventory_items").fetchall():
            inv_by_sup.setdefault(r["supplier_name"], []).append(dict(r))

        # Backfill purchase_orders for existing 5 supplier_deliveries rows first
        for d in conn.execute("SELECT d.*, s.name AS sup_name FROM supplier_deliveries d JOIN suppliers s ON s.id = d.supplier_id").fetchall():
            sample_item = (inv_by_sup.get(d["sup_name"]) or [None])[0]
            comp = sample_item["company"] if sample_item else "Ananth EMS Pvt Ltd"
            code = sample_item["part_code"] if sample_item else "STM32F407VGT6"
            ucost = float(sample_item["unit_price"]) if sample_item else 500.0
            exp_d = date.fromisoformat(d["expected_date"][:10])
            ord_d = (exp_d - timedelta(days=10)).isoformat()
            po_status = "Delayed" if float(d["delay_days"] or 0) > 0 else "Delivered"
            conn.execute(
                """
                INSERT OR IGNORE INTO purchase_orders (po_ref, supplier_id, company_name, part_code, qty_ordered, unit_cost, order_date, expected_date, status, is_demo)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (d["po_ref"], d["supplier_id"], comp, code, d["qty_ordered"], ucost, ord_d, d["expected_date"], po_status),
            )
            po_id = conn.execute("SELECT id FROM purchase_orders WHERE po_ref = ?", (d["po_ref"],)).fetchone()["id"]
            conn.execute("UPDATE supplier_deliveries SET po_id = ?, part_code = ? WHERE id = ?", (po_id, code, d["id"]))

        # Seed additional historical demo POs & deliveries (clear reliability spread!)
        extra_history = {
            "Mouser India": [(-150, 0, 500, 1), (-120, 0, 450, 2), (-90, 0, 600, 2), (-65, 0, 350, 1), (-45, 0, 400, 2), (-35, 1, 300, 2)],
            "Deccan Microtech": [(-145, 0, 800, 6), (-115, 0, 700, 7), (-85, 0, 900, 10), (-55, 0, 600, 8), (-40, 2, 500, 10)],
            "Element14 ESDM": [(-140, 0, 300, 2), (-105, 0, 250, 2), (-75, 2, 400, 4), (-50, 0, 350, 3), (-30, 3, 250, 3)],
            "Kaveri PCB Works": [(-155, 5, 250, 9), (-120, 8, 300, 12), (-90, 0, 200, 4), (-65, 6, 350, 14), (-40, 9, 280, 12)],
            "GlobalSemi Direct": [(-160, 7, 450, 11), (-125, 0, 400, 6), (-95, 9, 500, 16), (-70, 8, 350, 12), (-42, 6, 400, 11)],
        }
        seq = 200
        for s_name, entries in extra_history.items():
            sid = s_map.get(s_name)
            if not sid:
                continue
            sample_item = (inv_by_sup.get(s_name) or [None])[0]
            comp = sample_item["company"] if sample_item else "Ananth EMS Pvt Ltd"
            code = sample_item["part_code"] if sample_item else "STM32F407VGT6"
            ucost = float(sample_item["unit_price"]) if sample_item else 500.0
            for exp_off, delay_d, qty, defects in entries:
                seq += 1
                po_ref = f"PO-DEMO-{seq}"
                exp_dt = today + timedelta(days=exp_off)
                del_dt = exp_dt + timedelta(days=delay_d)
                ord_dt = exp_dt - timedelta(days=12)
                po_status = "Delayed" if delay_d > 0 else "Delivered"
                conn.execute(
                    """
                    INSERT OR IGNORE INTO purchase_orders (po_ref, supplier_id, company_name, part_code, qty_ordered, unit_cost, order_date, expected_date, status, is_demo)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                    """,
                    (po_ref, sid, comp, code, qty, ucost, ord_dt.isoformat(), exp_dt.isoformat(), po_status),
                )
                po_id = conn.execute("SELECT id FROM purchase_orders WHERE po_ref = ?", (po_ref,)).fetchone()["id"]
                conn.execute(
                    """
                    INSERT INTO supplier_deliveries (supplier_id, po_id, part_code, po_ref, expected_date, delivered_date, delay_days, qty_ordered, qty_defective, notes, is_demo)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                    """,
                    (sid, po_id, code, po_ref, exp_dt.isoformat(), del_dt.isoformat(), delay_d, qty, defects, "Demo data: historical PO delivery"),
                )

    # Always ensure suppliers table aggregates reconcile 100% with supplier_deliveries
    recompute_supplier_aggregates(conn)

    # 7. Immutable stock_transactions ledger reconciled 100% with inventory_items.quantity
    if conn.execute("SELECT COUNT(*) FROM stock_transactions").fetchone()[0] == 0:
        usage_totals = {
            r["part_code"]: int(r["u_sum"])
            for r in conn.execute("SELECT part_code, SUM(qty_used) AS u_sum FROM monthly_usage GROUP BY part_code").fetchall()
        }
        sold_totals = {}
        for o in conn.execute(
            """
            SELECT l.inventory_item_id, SUM(o.qty) AS s_sum
            FROM marketplace_orders o
            JOIN marketplace_listings l ON l.id = o.listing_id
            WHERE o.status != 'Cancelled' AND o.stock_deducted = 1 AND l.inventory_item_id IS NOT NULL
            GROUP BY l.inventory_item_id
            """
        ).fetchall():
            sold_totals[o["inventory_item_id"]] = int(o["s_sum"])

        for item in conn.execute("SELECT * FROM inventory_items").fetchall():
            consumed = usage_totals.get(item["part_code"], 0)
            sold = sold_totals.get(item["id"], 0)
            opening_qty = int(item["quantity"]) + consumed + sold
            p_date = item["purchase_date"] or (today - timedelta(days=max(180, int(item["days_idle"]) + 30))).isoformat()

            conn.execute(
                """
                INSERT INTO stock_transactions (inventory_item_id, part_code, company_name, tx_type, qty_delta, unit_price, total_value, ref_type, ref_id, event_date, notes, is_demo)
                VALUES (?, ?, ?, 'PURCHASE', ?, ?, ?, 'opening_stock', ?, ?, 'Demo data: opening reconciled purchase', 1)
                """,
                (item["id"], item["part_code"], item["company"], opening_qty, item["unit_price"], round(opening_qty * item["unit_price"], 2), str(item["id"]), p_date),
            )
            # Monthly consumption rows matching monthly_usage exactly
            for u in conn.execute("SELECT month, qty_used FROM monthly_usage WHERE part_code = ? ORDER BY month ASC", (item["part_code"],)).fetchall():
                if u["qty_used"] > 0:
                    conn.execute(
                        """
                        INSERT INTO stock_transactions (inventory_item_id, part_code, company_name, tx_type, qty_delta, unit_price, total_value, ref_type, ref_id, event_date, notes, is_demo)
                        VALUES (?, ?, ?, 'CONSUMPTION', ?, ?, ?, 'monthly_usage', ?, ?, 'Demo data: production consumption', 1)
                        """,
                        (item["id"], item["part_code"], item["company"], -int(u["qty_used"]), item["unit_price"], round(int(u["qty_used"]) * item["unit_price"], 2), u["month"], f"{u['month']}-28"),
                    )

        # Confirmed marketplace sales ledger entries
        for o in conn.execute(
            """
            SELECT o.*, l.inventory_item_id, l.part_code, l.seller_company
            FROM marketplace_orders o
            JOIN marketplace_listings l ON l.id = o.listing_id
            WHERE o.status != 'Cancelled' AND o.stock_deducted = 1
            """
        ).fetchall():
            conn.execute(
                """
                INSERT INTO stock_transactions (inventory_item_id, part_code, company_name, tx_type, qty_delta, unit_price, total_value, ref_type, ref_id, event_date, notes, is_demo)
                VALUES (?, ?, ?, 'SALE', ?, ?, ?, 'marketplace_order', ?, ?, 'Demo data: confirmed peer sale', 1)
                """,
                (o["inventory_item_id"], o["part_code"], o["seller_company"], -int(o["qty"]), o["unit_price"], o["total_amount"], str(o["id"]), str(o["created_at"])[:10]),
            )
