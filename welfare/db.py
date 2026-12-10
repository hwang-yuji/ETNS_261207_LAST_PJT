"""데이터베이스 연결.

- 기본(내 PC·테스트): SQLite 파일 (config.DATABASE)
- 환경변수 DATABASE_URL(또는 설정 DATABASE_URL)이 있으면: PostgreSQL (Supabase)

앱 코드는 SQLite 문법(? 자리표시자, row["col"]/row[0], cursor.lastrowid)으로 쓰고,
PostgreSQL일 때는 PgConnection이 쿼리를 바꿔서 실행합니다.
PostgreSQL 스키마는 supabase/migrations/ 에 있고 `supabase db push --remote`로 올립니다.
"""
import re
import sqlite3
from datetime import datetime

from flask import current_app, g
from werkzeug.security import generate_password_hash

from .regulations import join_codes, parse_target

SCHEMA = """
CREATE TABLE IF NOT EXISTS company (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    created_at  DATETIME DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS department (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id  INTEGER REFERENCES company(id),
    name        TEXT NOT NULL,
    created_at  DATETIME DEFAULT (datetime('now','localtime')),
    UNIQUE (company_id, name)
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
    created_at      DATETIME DEFAULT (datetime('now','localtime')),
    company_id      INTEGER REFERENCES company(id)
);

CREATE TABLE IF NOT EXISTS event_policy (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    category        TEXT NOT NULL,
    target          TEXT NOT NULL,
    amount          INTEGER NOT NULL,
    required_docs   TEXT,
    is_active       INTEGER NOT NULL DEFAULT 1,
    company_id      INTEGER REFERENCES company(id),
    relations       TEXT,                 -- 지원 대상 관계 코드 'SELF,SPOUSE' (regulations.RELATIONS)
    max_count       INTEGER,              -- 같은 대상자 기준 최대 지급 횟수 (없으면 제한 없음)
    min_tenure_months INTEGER,            -- 최소 근속 개월 (없으면 조건 없음)
    article_ref     TEXT,                 -- 근거 조항 (예: 경조금 규정 제5조 2항)
    benefit_type    TEXT NOT NULL DEFAULT '경조사',   -- 복리후생 종류 (regulations.BENEFIT_TYPES)
    amount_mode     TEXT NOT NULL DEFAULT 'FIXED'     -- FIXED: 정액 / ACTUAL: 실비(amount가 한도)
);

CREATE TABLE IF NOT EXISTS regulation_doc (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id      INTEGER NOT NULL REFERENCES company(id),
    title           TEXT NOT NULL,
    version         TEXT,
    effective_date  DATE,
    original_name   TEXT NOT NULL,
    stored_path     TEXT NOT NULL,
    size_bytes      INTEGER,
    uploaded_by     INTEGER REFERENCES user(id),
    is_current      INTEGER NOT NULL DEFAULT 1,
    uploaded_at     DATETIME DEFAULT (datetime('now','localtime'))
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
    created_at      DATETIME DEFAULT (datetime('now','localtime')),
    beneficiary_id       INTEGER REFERENCES family_member(id),  -- 경조 대상자 (본인이면 NULL)
    beneficiary_relation TEXT,                                   -- 신청 당시 대상자 관계 코드 ('SELF' = 본인)
    partner_id           INTEGER REFERENCES family_member(id)   -- 본인 결혼: 혼인 상대(배우자)
);

CREATE TABLE IF NOT EXISTS family_member (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id  INTEGER NOT NULL REFERENCES company(id),
    user_id     INTEGER NOT NULL REFERENCES user(id),
    relation    TEXT NOT NULL,              -- 관계 코드 (regulations.RELATIONS, SELF 제외)
    name        TEXT NOT NULL,
    birth_date  DATE,
    hr_ref      TEXT,                       -- 인사 시스템의 가족 번호 (있으면 이것으로 같은 사람을 찾음)
    source      TEXT NOT NULL DEFAULT 'MANUAL' CHECK (source IN ('CSV','MANUAL','HR')),
    is_active   INTEGER NOT NULL DEFAULT 1,
    created_at  DATETIME DEFAULT (datetime('now','localtime')),
    updated_at  DATETIME DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS attachment (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id  INTEGER NOT NULL REFERENCES application(id),
    original_name   TEXT NOT NULL,
    stored_path     TEXT NOT NULL,
    mime_type       TEXT,
    size_bytes      INTEGER,
    uploaded_at     DATETIME DEFAULT (datetime('now','localtime')),
    ocr_status      TEXT,                 -- 'CLEAN' = OCR 자동 판독 통과, NULL = 판독 안 함(담당자 확인)
    deleted_at      DATETIME              -- 처리(승인·반려·취소)가 끝나 원본 파일을 지운 시각
);

CREATE TABLE IF NOT EXISTS returned_file (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id  INTEGER NOT NULL REFERENCES application(id),
    original_name   TEXT NOT NULL,
    reason          TEXT NOT NULL,
    preview_path    TEXT,                 -- 개인정보를 가린 사본 (OCR이 만들어 준 것만, 원본은 저장하지 않음)
    preview_mime    TEXT,
    created_by      INTEGER REFERENCES user(id),   -- NULL = 자동 판독
    created_at      DATETIME DEFAULT (datetime('now','localtime'))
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
CREATE INDEX IF NOT EXISTS idx_regdoc_company ON regulation_doc(company_id, is_current);
CREATE INDEX IF NOT EXISTS idx_family_user    ON family_member(user_id, is_active);
CREATE INDEX IF NOT EXISTS idx_returned_app   ON returned_file(application_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_family_hr_ref ON family_member(company_id, hr_ref);
"""

DEFAULT_COMPANY = "이트너스"
DEFAULT_DEPARTMENTS = ["경영지원팀", "인사팀", "개발팀", "영업팀"]

DEFAULT_POLICIES = [
    ("결혼", "본인", 500000, "청첩장 또는 혼인관계증명서"),
    ("결혼", "자녀", 300000, "청첩장, 가족관계증명서"),
    ("출산", "본인·배우자", 300000, "출생증명서 또는 가족관계증명서"),
    ("조의", "부모·배우자", 500000, "사망진단서 또는 부고장, 가족관계증명서"),
    ("조의", "조부모·형제자매", 200000, "부고장, 가족관계증명서"),
    ("회갑·칠순", "부모", 200000, "가족관계증명서"),
]
# 경조사 말고 다른 복리후생 기본 항목: (종류, 항목, 대상, 금액·한도, 필수 증빙, 금액 방식)
DEFAULT_BENEFITS = [
    ("학자금", "자녀 대학 등록금", "자녀", 2000000, "등록금 납입증명서, 가족관계증명서", "ACTUAL"),
    ("의료비", "입원·수술비", "본인·배우자·자녀", 1000000, "진료비 영수증", "ACTUAL"),
    ("자기계발", "교육·도서비", "본인", 300000, "수강료 또는 도서 구입 영수증", "ACTUAL"),
    ("건강검진", "종합건강검진", "본인", 200000, "건강검진 수검 확인서", "FIXED"),
]


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------- PostgreSQL 어댑터
_PG_NOW = "to_char(now() at time zone 'Asia/Seoul', 'YYYY-MM-DD HH24:MI:SS')"
_USER_TABLE = re.compile(r"\b(FROM|JOIN|INTO|UPDATE)\s+user\b", re.IGNORECASE)
_INSERT = re.compile(r"^\s*INSERT\s+INTO\s+\"?(\w+)", re.IGNORECASE)
_TABLES_WITHOUT_ID = {"setting"}


def to_pg(sql, has_params):
    """SQLite용 쿼리를 PostgreSQL용으로 바꾼다."""
    sql = sql.replace("datetime('now','localtime')", _PG_NOW)
    sql = _USER_TABLE.sub(lambda m: f'{m.group(1)} "user"', sql)
    sql = re.sub(r"\bLIKE\b", "ILIKE", sql)  # SQLite LIKE처럼 영문 대소문자 구분 없이
    m = _INSERT.match(sql)
    if m and m.group(1).lower() not in _TABLES_WITHOUT_ID and "RETURNING" not in sql.upper():
        sql = sql.rstrip().rstrip(";") + " RETURNING id"
    if not has_params:
        return sql
    # 자리표시자 ? → %s (문자열 안은 그대로), 리터럴 % → %%
    out, quote = [], None
    for ch in sql:
        if ch == "%":
            out.append("%%")
        elif quote:
            out.append(ch)
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
            out.append(ch)
        elif ch == "?":
            out.append("%s")
        else:
            out.append(ch)
    return "".join(out)


class Row:
    """sqlite3.Row처럼 row[0], row["col"], dict(row), row.keys()를 모두 지원."""
    __slots__ = ("_keys", "_values", "_index")

    def __init__(self, keys, values):
        self._keys = keys
        self._values = tuple(values)
        self._index = {k: i for i, k in enumerate(keys)}

    def __getitem__(self, key):
        if isinstance(key, (int, slice)):
            return self._values[key]
        return self._values[self._index[key]]

    def keys(self):
        return list(self._keys)

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)

    def __repr__(self):
        return f"Row({dict(zip(self._keys, self._values))!r})"


class PgCursor:
    def __init__(self, cur, returning_id):
        self._cur = cur
        self._keys = [d.name for d in cur.description] if cur.description else []
        self.lastrowid = None
        self.rowcount = cur.rowcount
        self._buffer = None
        if returning_id:
            first = cur.fetchone()
            self.lastrowid = first[0] if first else None

    def fetchone(self):
        r = self._cur.fetchone()
        return Row(self._keys, r) if r is not None else None

    def fetchall(self):
        return [Row(self._keys, r) for r in self._cur.fetchall()]

    def __iter__(self):
        return iter(self.fetchall())


class PgConnection:
    def __init__(self, url, schema=None):
        import psycopg  # PostgreSQL을 쓸 때만 필요
        self.IntegrityError = psycopg.IntegrityError
        # prepare_threshold=None: Supabase 연결 풀러(트랜잭션 모드)와 호환
        self._conn = psycopg.connect(url, prepare_threshold=None, connect_timeout=10)
        if schema:
            self._conn.execute(f'SET search_path TO "{schema}"')
            self._conn.commit()

    def execute(self, sql, params=None):
        has_params = bool(params)
        pg_sql = to_pg(sql, has_params)
        cur = self._conn.cursor()
        cur.execute(pg_sql, tuple(params) if has_params else None)
        return PgCursor(cur, pg_sql.endswith(" RETURNING id") and not sql.rstrip().upper().endswith("RETURNING ID"))

    def executemany(self, sql, seq):
        for params in seq:
            self.execute(sql, params)

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            self.commit()
        else:
            self.rollback()
        return False


# ---------------------------------------------------------------- 연결
def connect(target, schema=None):
    """target이 postgres URL이면 PostgreSQL, 아니면 SQLite 파일 경로."""
    if isinstance(target, str) and target.startswith(("postgres://", "postgresql://")):
        return PgConnection(target, schema)
    conn = sqlite3.connect(target)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def db_target(config):
    return config.get("DATABASE_URL") or config["DATABASE"]


def is_postgres(config):
    return bool(config.get("DATABASE_URL"))


def get_db():
    if "db" not in g:
        cfg = current_app.config
        g.db = connect(db_target(cfg), cfg.get("DB_SCHEMA"))
    return g.db


def close_db(exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def _migrate_sqlite(conn):
    """예전 SQLite 파일에 회사(company) 구분을 더한다. 새 파일이면 할 일 없음."""
    def cols(table):
        return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}

    for table in ("user", "event_policy"):
        if "company_id" not in cols(table):
            conn.execute(f"ALTER TABLE {table} ADD COLUMN company_id INTEGER REFERENCES company(id)")
    if "company_id" not in cols("department"):
        # 부서명 UNIQUE를 회사별 UNIQUE로 바꾸려면 테이블을 다시 만들어야 한다
        conn.commit()
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.executescript("""
            CREATE TABLE department_new (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                company_id  INTEGER REFERENCES company(id),
                name        TEXT NOT NULL,
                created_at  DATETIME DEFAULT (datetime('now','localtime')),
                UNIQUE (company_id, name)
            );
            INSERT INTO department_new (id, name, created_at) SELECT id, name, created_at FROM department;
            DROP TABLE department;
            ALTER TABLE department_new RENAME TO department;
        """)
        conn.execute("PRAGMA foreign_keys = ON")
    # 규정표: 관계 코드·조건·근거 조항
    for col, typ in (("relations", "TEXT"), ("max_count", "INTEGER"),
                     ("min_tenure_months", "INTEGER"), ("article_ref", "TEXT")):
        if col not in cols("event_policy"):
            conn.execute(f"ALTER TABLE event_policy ADD COLUMN {col} {typ}")
    # 규정표: 복리후생 종류와 금액 방식
    for col, typ in (("benefit_type", "TEXT NOT NULL DEFAULT '경조사'"),
                     ("amount_mode", "TEXT NOT NULL DEFAULT 'FIXED'")):
        if col not in cols("event_policy"):
            conn.execute(f"ALTER TABLE event_policy ADD COLUMN {col} {typ}")
    # 신청: 경조 대상자
    for col, typ in (("beneficiary_id", "INTEGER REFERENCES family_member(id)"), ("beneficiary_relation", "TEXT"),
                     ("partner_id", "INTEGER REFERENCES family_member(id)")):
        if col not in cols("application"):
            conn.execute(f"ALTER TABLE application ADD COLUMN {col} {typ}")
    # 증빙: 자동 판독 결과, 처리 후 삭제 시각
    for col, typ in (("ocr_status", "TEXT"), ("deleted_at", "DATETIME")):
        if col not in cols("attachment"):
            conn.execute(f"ALTER TABLE attachment ADD COLUMN {col} {typ}")
    conn.executescript("""
        CREATE INDEX IF NOT EXISTS idx_user_company   ON user(company_id);
        CREATE INDEX IF NOT EXISTS idx_app_beneficiary ON application(beneficiary_id);
        CREATE INDEX IF NOT EXISTS idx_app_partner     ON application(partner_id);
        CREATE INDEX IF NOT EXISTS idx_policy_company ON event_policy(company_id);
    """)


def seed_company(conn, name):
    """회사를 만들고 기본 부서·복리후생 규정표(경조사 외 포함)를 넣는다. 새 회사 id를 돌려준다."""
    cid = conn.execute("INSERT INTO company (name) VALUES (?)", (name,)).lastrowid
    conn.executemany("INSERT INTO department (company_id, name) VALUES (?,?)",
                     [(cid, n) for n in DEFAULT_DEPARTMENTS])
    conn.executemany(
        """INSERT INTO event_policy (company_id, category, target, amount, required_docs, relations)
           VALUES (?,?,?,?,?,?)""",
        [(cid, *p, join_codes(parse_target(p[1]))) for p in DEFAULT_POLICIES])
    conn.executemany(
        """INSERT INTO event_policy (company_id, benefit_type, category, target, amount, required_docs,
                                     amount_mode, relations) VALUES (?,?,?,?,?,?,?,?)""",
        [(cid, *b, join_codes(parse_target(b[2]))) for b in DEFAULT_BENEFITS])
    return cid


def init_db(app):
    cfg = app.config
    conn = connect(db_target(cfg), cfg.get("DB_SCHEMA"))
    try:
        if not is_postgres(cfg):
            # PostgreSQL 스키마는 Supabase 마이그레이션으로 만든다.
            conn.executescript(SCHEMA)
            _migrate_sqlite(conn)
        if conn.execute("SELECT COUNT(*) FROM company").fetchone()[0] == 0:
            if conn.execute("SELECT COUNT(*) FROM department").fetchone()[0] == 0:
                seed_company(conn, DEFAULT_COMPANY)          # 새 DB
            else:
                conn.execute("INSERT INTO company (name) VALUES (?)", (DEFAULT_COMPANY,))
        # 회사 구분이 생기기 전 데이터는 첫 회사 소속으로
        first = conn.execute("SELECT MIN(id) FROM company").fetchone()[0]
        for table in ("department", "user", "event_policy"):
            conn.execute(f"UPDATE {table} SET company_id=? WHERE company_id IS NULL", (first,))
        # 관계 코드가 없는 예전 기준은 '대상' 문자열에서 옮겨 온다
        for p in conn.execute("SELECT id, target FROM event_policy WHERE relations IS NULL").fetchall():
            conn.execute("UPDATE event_policy SET relations=? WHERE id=?",
                         (join_codes(parse_target(p["target"])), p["id"]))
        conn.execute("INSERT INTO setting (key, value) VALUES ('EVENT_ANNUAL_LIMIT', ?) "
                     "ON CONFLICT(key) DO NOTHING",
                     (str(cfg["DEFAULT_EVENT_ANNUAL_LIMIT"]),))
        if conn.execute("SELECT COUNT(*) FROM user WHERE role='ADMIN'").fetchone()[0] == 0:
            dept = conn.execute("SELECT id FROM department ORDER BY id LIMIT 1").fetchone()
            # 관리자 초기 비밀번호: 설정 INITIAL_ADMIN_PASSWORD가 있으면 그 값 (공개 서버용)
            admin_pw = cfg.get("INITIAL_ADMIN_PASSWORD") or cfg["INITIAL_PASSWORD"]
            conn.execute(
                """INSERT INTO user (emp_no, name, department_id, position, role, password_hash, must_change_pw,
                                     company_id) VALUES ('admin', '관리자', ?, '관리자', 'ADMIN', ?, 1, ?)""",
                (dept["id"] if dept else None, generate_password_hash(admin_pw), first))
        conn.commit()
    finally:
        conn.close()
    app.teardown_appcontext(close_db)
