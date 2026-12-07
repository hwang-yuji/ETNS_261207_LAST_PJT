"""포인트 원장, 증빙 파일, 알림, 공통 조회 도우미."""
import math
import uuid
from datetime import date
from pathlib import Path

from flask import current_app, request, url_for

STATUS_LABELS = {
    "DRAFT": "임시저장",
    "SUBMITTED": "제출됨",
    "REVIEWING": "검토중",
    "APPROVED": "승인",
    "REJECTED": "반려",
    "SUPPLEMENT": "보완요청",
    "CANCELED": "취소됨",
}
TYPE_LABELS = {"EVENT": "경조사", "WELFARE": "복지포인트"}
TX_LABELS = {
    "ANNUAL_GRANT": "연간 지급",
    "EVENT_PAY": "경조사 지급",
    "WELFARE_USE": "복지포인트 사용",
    "ADJUST": "수동 조정",
}
ROLE_LABELS = {"ADMIN": "관리자", "EMPLOYEE": "직원"}
WELFARE_ITEMS = ["건강검진", "자기계발(도서·교육)", "여가·문화", "기타"]

EDITABLE_STATUSES = ("DRAFT", "SUPPLEMENT")
DECIDABLE_STATUSES = ("SUBMITTED", "REVIEWING")
PENDING_STATUSES = ("SUBMITTED", "REVIEWING", "SUPPLEMENT")      # 심사 중으로 보는 상태
OVER_LIMIT = "지원 범위를 초과하여 지원할 수 없습니다."

APP_SELECT = """
SELECT a.*, p.category, p.target, p.required_docs,
       u.emp_no, u.name AS user_name, d.name AS dept_name,
       r.name AS reviewer_name
FROM application a
LEFT JOIN event_policy p ON p.id = a.policy_id
JOIN user u ON u.id = a.user_id
LEFT JOIN department d ON d.id = u.department_id
LEFT JOIN user r ON r.id = a.reviewer_id
"""


def app_title(row):
    if row["app_type"] == "EVENT":
        if row["category"]:
            return f"경조사 · {row['category']}({row['target']})"
        return "경조사"
    return f"복지포인트 · {row['welfare_item'] or ''}"


# ---------------------------------------------------------------- 포인트
def balance(db, user_id):
    return db.execute(
        "SELECT COALESCE(SUM(amount), 0) FROM point_ledger WHERE user_id = ?", (user_id,)
    ).fetchone()[0]


def add_ledger(db, user_id, amount, tx_type, application_id=None, memo=None, created_by=None):
    db.execute(
        """INSERT INTO point_ledger (user_id, amount, tx_type, application_id, memo, created_by)
           VALUES (?,?,?,?,?,?)""",
        (user_id, amount, tx_type, application_id, memo, created_by),
    )


# ---------------------------------------------------------------- 설정 / 지원 한도
def get_setting(db, key, default=None):
    row = db.execute("SELECT value FROM setting WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(db, key, value):
    db.execute(
        """INSERT INTO setting (key, value, updated_at) VALUES (?, ?, datetime('now','localtime'))
           ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at""",
        (key, str(value)))


def event_limit(db):
    return parse_int(get_setting(db, "EVENT_ANNUAL_LIMIT"), current_app.config["DEFAULT_EVENT_ANNUAL_LIMIT"])


def event_usage(db, user_id, year, exclude_app_id=0):
    """경조사: 발생일 연도 기준 총 지원가능 / 지원받은 / 심사 중 / 남은 금액."""
    row = db.execute(
        f"""SELECT COALESCE(SUM(CASE WHEN status='APPROVED' THEN amount END),0) AS approved,
                   COALESCE(SUM(CASE WHEN status IN {PENDING_STATUSES} THEN amount END),0) AS pending
            FROM application WHERE user_id=? AND app_type='EVENT' AND substr(event_date,1,4)=? AND id != ?""",
        (user_id, str(year), exclude_app_id or 0)).fetchone()
    limit = event_limit(db)
    return {"kind": "EVENT", "year": int(year), "limit": limit, "approved": row["approved"],
            "pending": row["pending"], "remaining": max(0, limit - row["approved"] - row["pending"])}


def welfare_usage(db, user_id, exclude_app_id=0):
    """복지포인트: 잔액이 총 지원가능 금액, 심사 중 사용 신청을 빼고 남은 금액만 신청 가능."""
    bal = balance(db, user_id)
    pending = db.execute(
        f"""SELECT COALESCE(SUM(amount),0) FROM application
            WHERE user_id=? AND app_type='WELFARE' AND status IN {PENDING_STATUSES} AND id != ?""",
        (user_id, exclude_app_id or 0)).fetchone()[0]
    used = db.execute(
        """SELECT COALESCE(-SUM(amount),0) FROM point_ledger
           WHERE user_id=? AND tx_type='WELFARE_USE' AND substr(created_at,1,4)=?""",
        (user_id, str(date.today().year))).fetchone()[0]
    return {"kind": "WELFARE", "year": date.today().year, "limit": bal, "approved": used,
            "pending": pending, "remaining": max(0, bal - pending)}


def over_limit_message(usage, amount):
    if usage["kind"] == "EVENT":
        return (f"{OVER_LIMIT} {usage['year']}년 경조사 총 지원가능 금액 {usage['limit']:,}P 중 "
                f"지원받은 금액 {usage['approved']:,}P, 심사 중 {usage['pending']:,}P로 "
                f"남은 금액은 {usage['remaining']:,}P입니다. (신청 금액 {amount:,}P)")
    return (f"{OVER_LIMIT} 복지포인트 잔액 {usage['limit']:,}P 중 심사 중인 사용 신청 {usage['pending']:,}P를 빼면 "
            f"남은 금액은 {usage['remaining']:,}P입니다. (신청 금액 {amount:,}P)")


def notify(db, user_id, message, link=None):
    db.execute("INSERT INTO notification (user_id, message, link) VALUES (?,?,?)",
               (user_id, message, link))


def notify_admins(db, message, link=None):
    for row in db.execute("SELECT id FROM user WHERE role='ADMIN' AND is_active=1").fetchall():
        notify(db, row["id"], message, link)


# ---------------------------------------------------------------- 증빙 파일
_MAGIC = {
    "pdf": (b"%PDF-",),
    "png": (b"\x89PNG\r\n\x1a\n",),
    "jpg": (b"\xff\xd8\xff",),
    "jpeg": (b"\xff\xd8\xff",),
}
_MIME = {"pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg"}


def read_uploads(files):
    """업로드 파일을 검증해 메모리로 읽는다. (통과 목록, 오류 메시지 목록)"""
    max_size = current_app.config["MAX_FILE_SIZE"]
    ok, errors = [], []
    for f in files:
        if not f or not f.filename:
            continue
        name = f.filename.replace("\\", "/").rsplit("/", 1)[-1].strip()[:200] or "file"
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if ext not in _MAGIC:
            errors.append(f"{name}: PDF, JPG, PNG 파일만 올릴 수 있습니다.")
            continue
        data = f.read(max_size + 1)
        if len(data) > max_size:
            errors.append(f"{name}: 파일 크기가 {max_size // (1024 * 1024)}MB를 넘습니다.")
            continue
        if not data:
            errors.append(f"{name}: 빈 파일입니다.")
            continue
        if not data.startswith(_MAGIC[ext]):
            errors.append(f"{name}: 파일 내용이 {ext.upper()} 형식이 아닙니다.")
            continue
        ok.append({"name": name, "ext": ext, "data": data})
    return ok, errors


def save_uploads(db, application_id, items):
    root = Path(current_app.config["UPLOAD_DIR"])
    rel_dir = Path(str(date.today().year)) / str(application_id)
    (root / rel_dir).mkdir(parents=True, exist_ok=True)
    for it in items:
        filename = f"{uuid.uuid4().hex}.{it['ext']}"
        (root / rel_dir / filename).write_bytes(it["data"])
        db.execute(
            """INSERT INTO attachment (application_id, original_name, stored_path, mime_type, size_bytes)
               VALUES (?,?,?,?,?)""",
            (application_id, it["name"], (rel_dir / filename).as_posix(), _MIME[it["ext"]], len(it["data"])),
        )


def attachment_path(row):
    root = Path(current_app.config["UPLOAD_DIR"]).resolve()
    path = (root / row["stored_path"]).resolve()
    if root not in path.parents:
        raise FileNotFoundError(row["stored_path"])
    return path


def delete_attachment_file(row):
    try:
        attachment_path(row).unlink(missing_ok=True)
    except FileNotFoundError:
        pass


# ---------------------------------------------------------------- 공통
def paginate(db, sql, params, page=None):
    per = current_app.config["PER_PAGE"]
    try:
        page = int(page or request.args.get("page", 1))
    except ValueError:
        page = 1
    total = db.execute(f"SELECT COUNT(*) FROM ({sql})", params).fetchone()[0]
    pages = max(1, math.ceil(total / per))
    page = min(max(1, page), pages)
    rows = db.execute(f"{sql} LIMIT ? OFFSET ?", [*params, per, (page - 1) * per]).fetchall()
    return rows, {"page": page, "pages": pages, "total": total}


def page_url(n):
    args = request.args.to_dict()
    args["page"] = n
    return url_for(request.endpoint, **(request.view_args or {}), **args)


def parse_int(value, default=None):
    try:
        return int(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return default


def parse_date(value):
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None
