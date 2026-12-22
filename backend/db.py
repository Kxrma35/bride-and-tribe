import os
import sqlite3
from pathlib import Path

# Live site: Postgres, through DATABASE_URL. On a laptop: a local SQLite file.
DATABASE_URL = os.environ.get("DATABASE_URL", "")
DB_PATH = Path(os.environ.get("DB_DIR", Path(__file__).parent)) / "brideandtribe.db"

if DATABASE_URL:
    import psycopg
    from psycopg.rows import dict_row

    IntegrityError = psycopg.IntegrityError
else:
    if os.environ.get("RENDER"):
        raise RuntimeError("Set DATABASE_URL: files saved on Render are lost on every restart")
    IntegrityError = sqlite3.IntegrityError


class Database:
    """One connection. Queries use ? placeholders on both databases."""

    def __init__(self):
        if DATABASE_URL:
            # Prepared statements don't work through Supabase's connection pooler
            self.conn = psycopg.connect(
                DATABASE_URL, row_factory=dict_row, prepare_threshold=None, connect_timeout=10
            )
        else:
            self.conn = sqlite3.connect(DB_PATH)
            self.conn.row_factory = sqlite3.Row
            self.conn.execute("PRAGMA foreign_keys = ON")

    def execute(self, sql, params=()):
        if DATABASE_URL:
            sql = sql.replace("?", "%s")
        return self.conn.execute(sql, params)

    def insert(self, sql, params):
        """Run an INSERT and return the new row's id."""
        return self.execute(sql + " RETURNING id", params).fetchone()["id"]

    def commit(self):
        self.conn.commit()

    def rollback(self):
        self.conn.rollback()

    def close(self):
        self.conn.close()


def get_db():
    return Database()


TABLES = ("users", "dresses", "appointments", "orders", "testimonials")
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id {id_type},
    name TEXT NOT NULL,
    email TEXT UNIQUE NOT NULL,
    phone TEXT,
    password_hash TEXT NOT NULL,
    created_at {time_type} DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dresses (
    id {id_type},
    name TEXT NOT NULL,
    designer TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'wedding',
    style_code TEXT,
    description TEXT,
    price_kes INTEGER NOT NULL,
    image_url TEXT,
    available INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS appointments (
    id {id_type},
    name TEXT NOT NULL,
    phone TEXT NOT NULL,
    email TEXT,
    preferred_date TEXT,
    time_slot TEXT,
    notes TEXT,
    status TEXT DEFAULT 'unpaid',
    created_at {time_type} DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS orders (
    id {id_type},
    user_id INTEGER REFERENCES users(id),
    dress_id INTEGER REFERENCES dresses(id),
    appointment_id INTEGER REFERENCES appointments(id),
    amount_kes INTEGER NOT NULL,
    order_type TEXT NOT NULL DEFAULT 'deposit',
    status TEXT NOT NULL DEFAULT 'pending',
    checkout_request_id TEXT,
    mpesa_receipt TEXT,
    phone TEXT,
    created_at {time_type} DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS testimonials (
    id {id_type},
    author TEXT NOT NULL,
    body TEXT NOT NULL
);
"""

SEED_DRESSES = [
    ("June", "Allure Bridals", "wedding", "A1201", "Fitted mermaid gown with hand-beaded lace bodice.", 185000, "images/dresses/june.jpeg"),
    ("Bev", "Allure Bridals", "wedding", "A1214", "Classic ballgown with sweetheart neckline.", 210000, "images/dresses/bev.jpeg"),
    ("Abby", "Allure Romance", "wedding", "R3410", "Soft A-line gown in shimmering chiffon.", 145000, "images/dresses/abby.jpeg"),
]

SEED_TESTIMONIALS = [
    ("Lindsey K.", "It was perfect. I walked away feeling so beautiful."),
    ("Hailey H.", "The whole team made the process so fun and easy."),
    ("Nicole R.", "They helped me find the perfect dress. Everyone is still talking about it."),
]


def schema_statements():
    sql = SCHEMA.format(
        id_type="INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY"
        if DATABASE_URL else "INTEGER PRIMARY KEY AUTOINCREMENT",
        time_type="TIMESTAMPTZ" if DATABASE_URL else "TEXT",
    )
    statements = [s.strip() for s in sql.split(";") if s.strip()]
    if DATABASE_URL:
        # Closes Supabase's public API to these tables; only this backend can read them
        statements += [f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY" for t in TABLES]
    return statements


def init_db():
    db = get_db()
    try:
        for statement in schema_statements():
            db.execute(statement)
        if not db.execute("SELECT id FROM dresses LIMIT 1").fetchone():
            for dress in SEED_DRESSES:
                db.execute(
                    """INSERT INTO dresses
                       (name, designer, category, style_code, description, price_kes, image_url)
                       VALUES (?,?,?,?,?,?,?)""",
                    dress,
                )
            for testimonial in SEED_TESTIMONIALS:
                db.execute("INSERT INTO testimonials (author, body) VALUES (?,?)", testimonial)
        db.commit()
    finally:
        db.close()
