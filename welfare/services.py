"""포인트 원장, 증빙 파일, 알림, 공통 조회 도우미."""
import math
import uuid
from datetime import date

from flask import current_app, request, url_for

from . import storage

STATUS_LABELS = {
    "DRAFT": "임시 저장",
    "SUBMITTED": "제출됨",
    "REVIEWING": "검토 중",
    "APPROVED": "승인",
    "REJECTED": "반려",
    "SUPPLEMENT": "보완 요청",
    "CANCELED": "취소됨",
}
TYPE_LABELS = {"EVENT": "복리후생", "WELFARE": "복지포인트"}
TX_LABELS = {
    "ANNUAL_GRANT": "연간 지급",
    "EVENT_PAY": "복리후생 지급",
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
SELECT a.*, p.category, p.target, p.required_docs, p.benefit_type, p.amount_mode,
       u.emp_no, u.name AS user_name, u.company_id, d.name AS dept_name, c.name AS company_name,
       r.name AS reviewer_name,
       fm.name AS beneficiary_name, fm.birth_date AS beneficiary_birth
FROM application a
LEFT JOIN event_policy p ON p.id = a.policy_id
JOIN user u ON u.id = a.user_id
LEFT JOIN department d ON d.id = u.department_id
LEFT JOIN company c ON c.id = u.company_id
LEFT JOIN user r ON r.id = a.reviewer_id
LEFT JOIN family_member fm ON fm.id = a.beneficiary_id
"""


def app_title(row):
    if row["app_type"] == "EVENT":
        kind = (row["benefit_type"] if "benefit_type" in row.keys() else None) or "경조사"
        if row["category"]:
            return f"{kind} · {row['category']}({row['target']})"
        return kind
    return f"복지포인트 · {row['welfare_item'] or ''}"


# 신청이 지나가는 단계 (관리자·직원 화면의 진행 단계 표시)
STATUS_FLOW = [
    ("DRAFT", "임시 저장", "직원이 작성 중 (아직 관리자에게 안 보임)"),
    ("SUBMITTED", "제출됨", "직원이 제출, 담당자 확인 전"),
    ("REVIEWING", "검토 중", "담당자가 규정·증빙 확인 중"),
    ("SUPPLEMENT", "보완 요청(반송)", "서류 보완이 필요해 직원에게 돌려보냄 → 고쳐서 다시 제출하면 '제출됨'"),
    ("APPROVED", "승인", "지원 확정 (지급)"),
    ("REJECTED", "반려", "지원 대상이 아님 (종료)"),
]
RETURN_ACTIONS = ("APP_SUPPLEMENT", "APP_AUTO_RETURN")


def submit_label(row):
    """'경조사 · 결혼(본인)'처럼 접수 안내에 쓰는 신청 이름 (신청 목록의 이름과 같은 형식)."""
    kind = row["benefit_type"] or "복리후생"
    if not row["category"]:
        return kind
    return f"{kind} · {row['category']}({row['target']})" if row["target"] else f"{kind} · {row['category']}"


def return_history(db, app_ids):
    """신청번호별 반송(보완 요청) 이력 [{at, reason}] — 감사 로그에서 찾는다 (오래된 순)."""
    ids = [int(i) for i in app_ids if i]
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    rows = db.execute(
        f"""SELECT target, action, detail, created_at FROM audit_log
            WHERE action IN ({",".join("?" * len(RETURN_ACTIONS))}) AND target IN ({marks})
            ORDER BY id""",
        (*RETURN_ACTIONS, *[f"application:{i}" for i in ids])).fetchall()
    out = {}
    for r in rows:
        reason = r["detail"] or ""
        if r["action"] == "APP_AUTO_RETURN":
            reason = f"[자동 반송] {reason}: 주민등록번호 뒷자리가 가려지지 않은 서류"
        out.setdefault(int(r["target"].split(":")[1]), []).append(
            {"at": str(r["created_at"] or "")[:16], "reason": reason})
    return out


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


def limit_key(company_id):
    return f"EVENT_ANNUAL_LIMIT:{company_id}"


def event_limit(db, company_id):
    """회사별 직원 1인당 연간 경조사 총 지원가능 금액. 회사 설정이 없으면 공통 설정 → 기본값."""
    value = get_setting(db, limit_key(company_id)) or get_setting(db, "EVENT_ANNUAL_LIMIT")
    return parse_int(value, current_app.config["DEFAULT_EVENT_ANNUAL_LIMIT"])


def contact_key(company_id):
    return f"HR_CONTACT:{company_id}"


def hr_contact(db, company_id):
    """회사별 복리후생 담당자 이름·연락처 (설정 표에 '이름|연락처'로 저장). 없으면 None."""
    if not company_id:
        return None
    name, _, phone = (get_setting(db, contact_key(company_id)) or "").partition("|")
    if not (name.strip() or phone.strip()):
        return None
    return {"name": name.strip(), "phone": phone.strip()}


def set_hr_contact(db, company_id, name, phone):
    set_setting(db, contact_key(company_id), f"{name.strip()[:30]}|{phone.strip()[:30]}")


def pending_reset_requests(db, emp_nos=None):
    """관리자가 아직 초기화하지 않은 비밀번호 초기화 요청 {사번: 요청 시각}."""
    sql = ("SELECT action, target, created_at FROM audit_log WHERE action IN ('PW_RESET_REQUEST','PW_RESET')")
    params = []
    if emp_nos:
        sql += f" AND target IN ({','.join('?' * len(emp_nos))})"
        params = list(emp_nos)
    pending = {}
    for r in db.execute(sql + " ORDER BY id", params).fetchall():
        if r["action"] == "PW_RESET_REQUEST":
            pending[r["target"]] = str(r["created_at"] or "")[:16]
        else:
            pending.pop(r["target"], None)
    return pending


def reset_request_list(db):
    """모든 고객사의 처리 대기 중인 비밀번호 초기화 요청 (관리자 오른쪽 아래 알림용)."""
    pending = pending_reset_requests(db)
    if not pending:
        return []
    marks = ",".join("?" * len(pending))
    rows = db.execute(f"""SELECT u.id, u.emp_no, u.name, u.company_id, c.name AS company_name,
                                 d.name AS dept_name
                          FROM user u LEFT JOIN company c ON c.id=u.company_id
                          LEFT JOIN department d ON d.id=u.department_id
                          WHERE u.role='EMPLOYEE' AND u.is_active=1 AND u.emp_no IN ({marks})
                          ORDER BY u.emp_no""", list(pending)).fetchall()
    items = [{**dict(r), "at": pending[r["emp_no"]]} for r in rows]
    return sorted(items, key=lambda r: r["at"], reverse=True)


def user_company(db, user_id):
    row = db.execute("SELECT company_id FROM user WHERE id=?", (user_id,)).fetchone()
    return row["company_id"] if row else None


def companies(db):
    return db.execute("SELECT * FROM company ORDER BY id").fetchall()


def event_usage(db, user_id, year, exclude_app_id=0):
    """복리후생(경조사 포함 모든 종류): 발생일 연도 기준 총 지원가능 / 지원받은 / 심사 중 / 남은 금액. (한도는 소속 회사 기준)"""
    row = db.execute(
        f"""SELECT COALESCE(SUM(CASE WHEN status='APPROVED' THEN amount END),0) AS approved,
                   COALESCE(SUM(CASE WHEN status IN {PENDING_STATUSES} THEN amount END),0) AS pending
            FROM application WHERE user_id=? AND app_type='EVENT' AND substr(event_date,1,4)=? AND id != ?""",
        (user_id, str(year), exclude_app_id or 0)).fetchone()
    limit = event_limit(db, user_company(db, user_id))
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
        return (f"{OVER_LIMIT} {usage['year']}년 경조사 총 지원가능 금액 {usage['limit']:,}원 중 "
                f"지원받은 금액 {usage['approved']:,}원, 심사 중 {usage['pending']:,}원으로 "
                f"남은 금액은 {usage['remaining']:,}원입니다. (신청 금액 {amount:,}원)")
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
        ok.append({"name": name, "ext": ext, "data": data, "mime": _MIME[ext]})
    return ok, errors


def save_uploads(db, application_id, items):
    rel_dir = f"{date.today().year}/{application_id}"
    for it in items:
        rel_path = f"{rel_dir}/{uuid.uuid4().hex}.{it['ext']}"
        storage.save(rel_path, it["data"], _MIME[it["ext"]])
        db.execute(
            """INSERT INTO attachment (application_id, original_name, stored_path, mime_type, size_bytes, ocr_status)
               VALUES (?,?,?,?,?,?)""",
            (application_id, it["name"], rel_path, _MIME[it["ext"]], len(it["data"]), it.get("ocr")),
        )


def live_attachments(db, application_id):
    """아직 지우지 않은 증빙 (처리가 끝나면 원본은 지워진다)."""
    return db.execute("SELECT * FROM attachment WHERE application_id=? AND deleted_at IS NULL ORDER BY id",
                      (application_id,)).fetchall()


def purge_attachments(db, application_id):
    """처리(승인·반려·취소)가 끝난 신청의 증빙 원본을 바로 지운다. 파일 이름·크기 기록만 남긴다."""
    rows = live_attachments(db, application_id)
    for row in rows:
        storage.delete(row["stored_path"])
        db.execute("UPDATE attachment SET deleted_at=datetime('now','localtime'), stored_path='' WHERE id=?",
                   (row["id"],))
    return len(rows)


def save_returned(db, application_id, name, reason, preview=None, preview_mime=None, created_by=None):
    """개인정보 때문에 반송된 서류: 원본 없이 사유와 '가린 사본'(있으면)만 남긴다."""
    path = None
    if preview:
        path = f"returned/{application_id}/{uuid.uuid4().hex}.{'png' if preview_mime == 'image/png' else 'jpg'}"
        storage.save(path, preview, preview_mime)
    db.execute("""INSERT INTO returned_file (application_id, original_name, reason, preview_path, preview_mime,
                                             created_by) VALUES (?,?,?,?,?,?)""",
               (application_id, name, reason, path, preview_mime if path else None, created_by))


def returned_files(db, application_id):
    return db.execute("SELECT * FROM returned_file WHERE application_id=? ORDER BY id",
                      (application_id,)).fetchall()


def read_attachment(row):
    """증빙 파일 내용(bytes). 없으면 FileNotFoundError."""
    return storage.read(row["stored_path"])


def delete_attachment_file(row):
    storage.delete(row["stored_path"])


# ---------------------------------------------------------------- 공통
def paginate(db, sql, params, page=None):
    per = current_app.config["PER_PAGE"]
    try:
        page = int(page or request.args.get("page", 1))
    except ValueError:
        page = 1
    total = db.execute(f"SELECT COUNT(*) FROM ({sql}) AS sub", params).fetchone()[0]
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
