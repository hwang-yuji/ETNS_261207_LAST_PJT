import sqlite3
from datetime import datetime

from flask import current_app, g
from werkzeug.security import generate_password_hash

SCHEMA = """
CREATE TABLE IF NOT EXISTS department (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    created_at  DATETIME DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS user (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    emp_no          TEXT NOT NULL UNIQUE,
    name            TEXT NOT NULL,
    department_id   INTEGER REFERENCES department(id),
    position        TEXT,
    email           TEXT,
    phone           TEXT,
    hire_date       DATE,
    role            TEXT NOT NULL CHECK (role IN ('ADMIN','EMPLOYEE')),
    password_hash   TEXT NOT NULL,
    must_change_pw  INTEGER NOT NULL DEFAULT 1,
    failed_count    INTEGER NOT NULL DEFAULT 0,
    locked_until    DATETIME,
    is_active       INTEGER NOT NULL DEFAULT 1,
    pw_changed_at   DATETIME,
    created_at      DATETIME DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS event_policy (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    category        TEXT NOT NULL,
    target          TEXT NOT NULL,
    amount          INTEGER NOT NULL,
    required_docs   TEXT,
    is_active       INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS application (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES user(id),
    app_type        TEXT NOT NULL CHECK (app_type IN ('EVENT','WELFARE')),
    policy_id       INTEGER REFERENCES event_policy(id),
    welfare_item    TEXT,
    event_date      DATE,
    amount          INTEGER NOT NULL,
    reason          TEXT,
    status          TEXT NOT NULL DEFAULT 'DRAFT'
                    CHECK (status IN ('DRAFT','SUBMITTED','REVIEWING',
                                      'APPROVED','REJECTED','SUPPLEMENT','CANCELED')),
    reject_reason   TEXT,
    reviewer_id     INTEGER REFERENCES user(id),
    submitted_at    DATETIME,
    reviewed_at     DATETIME,
    created_at      DATETIME DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS attachment (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id  INTEGER NOT NULL REFERENCES application(id),
    original_name   TEXT NOT NULL,
    stored_path     TEXT NOT NULL,
    mime_type       TEXT,
    size_bytes      INTEGER,
    uploaded_at     DATETIME DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS point_ledger (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES user(id),
    amount          INTEGER NOT NULL,
    tx_type         TEXT NOT NULL CHECK (tx_type IN
                    ('ANNUAL_GRANT','EVENT_PAY','WELFARE_USE','ADJUST')),
    application_id  INTEGER REFERENCES application(id),
    memo            TEXT,
    created_by      INTEGER REFERENCES user(id),
    created_at      DATETIME DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS notification (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES user(id),
    message     TEXT NOT NULL,
    link        TEXT,
    is_read     INTEGER NOT NULL DEFAULT 0,
    created_at  DATETIME DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS setting (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL,
    updated_at  DATETIME DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS audit_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_id    INTEGER REFERENCES user(id),
    action      TEXT NOT NULL,
    target      TEXT,
    detail      TEXT,
    ip          TEXT,
    created_at  DATETIME DEFAULT (datetime('now','localtime'))
);

CREATE INDEX IF NOT EXISTS idx_app_user    ON application(user_id);
CREATE INDEX IF NOT EXISTS idx_app_status  ON application(status);
CREATE INDEX IF NOT EXISTS idx_ledger_user ON point_ledger(user_id);
CREATE INDEX IF NOT EXISTS idx_att_app     ON attachment(application_id);
CREATE INDEX IF NOT EXISTS idx_noti_user   ON notification(user_id, is_read);
"""

DEFAULT_DEPARTMENTS = ["경영지원팀", "인사팀", "개발팀", "영업팀"]

DEFAULT_POLICIES = [
    ("결혼", "본인", 500000, "청첩장 또는 혼인관계증명서"),
    ("결혼", "자녀", 300000, "청첩장, 가족관계증명서"),
    ("출산", "본인·배우자", 300000, "출생증명서 또는 가족관계증명서"),
    ("조의", "부모·배우자", 500000, "사망진단서 또는 부고장, 가족관계증명서"),
    ("조의", "조부모·형제자매", 200000, "부고장, 가족관계증명서"),
    ("회갑·칠순", "부모", 200000, "가족관계증명서"),
]


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def connect(path):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_db():
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_db(app):
    conn = connect(app.config["DATABASE"])
    try:
        conn.executescript(SCHEMA)
        if conn.execute("SELECT COUNT(*) FROM department").fetchone()[0] == 0:
            conn.executemany("INSERT INTO department (name) VALUES (?)",
                             [(n,) for n in DEFAULT_DEPARTMENTS])
        if conn.execute("SELECT COUNT(*) FROM event_policy").fetchone()[0] == 0:
            conn.executemany(
                "INSERT INTO event_policy (category, target, amount, required_docs) VALUES (?,?,?,?)",
                DEFAULT_POLICIES)
        conn.execute("INSERT OR IGNORE INTO setting (key, value) VALUES ('EVENT_ANNUAL_LIMIT', ?)",
                     (str(app.config["DEFAULT_EVENT_ANNUAL_LIMIT"]),))
        if conn.execute("SELECT COUNT(*) FROM user WHERE role='ADMIN'").fetchone()[0] == 0:
            dept = conn.execute("SELECT id FROM department ORDER BY id LIMIT 1").fetchone()
            conn.execute(
                """INSERT INTO user (emp_no, name, department_id, position, role, password_hash, must_change_pw)
                   VALUES ('admin', '관리자', ?, '관리자', 'ADMIN', ?, 1)""",
                (dept["id"] if dept else None,
                 generate_password_hash(app.config["INITIAL_PASSWORD"])))
        conn.commit()
    finally:
        conn.close()
    app.teardown_appcontext(close_db)
