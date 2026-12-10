import csv
import io
import re
from datetime import date

from flask import (Blueprint, Response, abort, current_app, flash, g, jsonify, redirect, render_template,
                   request, session, url_for)
from werkzeug.security import generate_password_hash

from . import eligibility as E
from . import faq as FAQ
from . import family as F
from . import guide as G
from . import ocr as O
from . import regulations as R
from . import services as S
from .db import get_db, now_str, seed_company
from .security import admin_guard, audit, safe_next

bp = Blueprint("admin", __name__, url_prefix="/admin")
bp.before_request(admin_guard)

EMP_NO_RE = re.compile(r"^[A-Za-z0-9_-]{2,20}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ================================================================ 회사 탭
@bp.before_request
def load_company():
    """관리자 화면은 상단 탭에서 고른 회사 기준으로 보여준다."""
    if g.user is None or g.user["role"] != "ADMIN":
        return
    db = get_db()
    g.companies = S.companies(db)
    by_id = {c["id"]: c for c in g.companies}
    cid = session.get("company_id")
    if cid not in by_id:
        cid = g.companies[0]["id"] if g.companies else None
        session["company_id"] = cid
    g.company = by_id.get(cid)
    g.company_pending = {
        r["company_id"]: r["cnt"] for r in db.execute(
            """SELECT u.company_id, COUNT(*) AS cnt FROM application a JOIN user u ON u.id=a.user_id
               WHERE a.status IN ('SUBMITTED','REVIEWING') GROUP BY u.company_id""").fetchall()}


def _cid():
    return g.company["id"]


def _use_company(cid):
    """다른 회사 직원의 화면을 열면 상단 탭도 그 회사로 맞춘다."""
    if cid and cid != session.get("company_id") and any(c["id"] == cid for c in g.companies):
        session["company_id"] = cid
        g.company = next(c for c in g.companies if c["id"] == cid)


@bp.get("/company/<int:cid>")
def switch_company(cid):
    if not any(c["id"] == cid for c in g.companies):
        abort(404)
    session["company_id"] = cid
    nxt = safe_next(request.args.get("next"))
    # 상세·수정 화면(번호가 들어간 주소)은 회사가 바뀌면 의미가 없으니 목록으로
    if not nxt or not nxt.startswith("/admin") or re.search(r"/\d+", nxt):
        nxt = url_for("admin.dashboard")
    return redirect(nxt)


@bp.route("/companies", methods=["GET", "POST"])
def companies():
    db = get_db()
    if request.method == "POST":
        name = request.form.get("name", "").strip()[:50]
        if not name:
            flash("회사명을 입력해 주세요.", "error")
        elif db.execute("SELECT 1 FROM company WHERE name=?", (name,)).fetchone():
            flash("이미 있는 회사명입니다.", "error")
        else:
            cid = seed_company(db, name)
            audit("COMPANY_CREATE", name, commit=False)
            db.commit()
            session["company_id"] = cid
            flash(f"{name}을(를) 추가했습니다. 기본 부서와 경조사 기준이 함께 만들어졌습니다.", "success")
        return redirect(url_for("admin.companies"))
    rows = db.execute(
        """SELECT c.*,
                  (SELECT COUNT(*) FROM user u WHERE u.company_id=c.id AND u.role='EMPLOYEE' AND u.is_active=1)
                    AS employees,
                  (SELECT COUNT(*) FROM application a JOIN user u ON u.id=a.user_id
                    WHERE u.company_id=c.id AND a.status IN ('SUBMITTED','REVIEWING')) AS pending
           FROM company c ORDER BY c.id""").fetchall()
    return render_template("admin/companies.html", rows=rows,
                           contacts={c["id"]: S.hr_contact(db, c["id"]) for c in rows},
                           demo_ocr=O.demo_on(), real_ocr=bool(current_app.config.get("OCR_PROVIDER")),
                           faq_ai=FAQ.ai_enabled())


@bp.post("/companies/<int:cid>/update")
def company_update(cid):
    db = get_db()
    name = request.form.get("name", "").strip()[:50]
    old = db.execute("SELECT name FROM company WHERE id=?", (cid,)).fetchone()
    if old is None:
        abort(404)
    if not name:
        flash("회사명을 입력해 주세요.", "error")
    elif db.execute("SELECT 1 FROM company WHERE name=? AND id!=?", (name, cid)).fetchone():
        flash("이미 있는 회사명입니다.", "error")
    else:
        db.execute("UPDATE company SET name=? WHERE id=?", (name, cid))
        audit("COMPANY_UPDATE", old["name"], f"{old['name']} → {name}")
        flash("회사명을 바꿨습니다.", "success")
    return redirect(url_for("admin.companies"))


@bp.post("/companies/<int:cid>/contact")
def company_contact(cid):
    db = get_db()
    company = db.execute("SELECT name FROM company WHERE id=?", (cid,)).fetchone()
    if company is None:
        abort(404)
    name = request.form.get("contact_name", "").strip()[:30]
    phone = request.form.get("contact_phone", "").strip()[:30]
    if phone and not re.fullmatch(r"[0-9+\-() ]{4,30}", phone):
        flash("전화번호는 숫자와 - 만 써 주세요. (예: 02-1234-5678)", "error")
        return redirect(url_for("admin.companies"))
    S.set_hr_contact(db, cid, name, phone)
    audit("COMPANY_CONTACT", company["name"], f"{name} {phone}".strip() or "(지움)")
    flash(f"{company['name']} 복리후생 담당자 연락처를 " + ("저장했습니다." if name or phone else "지웠습니다."), "success")
    return redirect(url_for("admin.companies"))


@bp.post("/settings/demo-ocr")
def demo_ocr_update():
    on = request.form.get("on") == "1"
    S.set_setting(get_db(), O.DEMO_SETTING, "1" if on else "0")
    audit("DEMO_OCR", "주민번호 자동 판독(시연용)", "켬" if on else "끔")
    flash("시연용 주민번호 자동 판독을 " + ("켰습니다. 직원이 올린 PDF에 가려지지 않은 주민번호가 있으면 자동 반송됩니다."
                                       if on else "껐습니다."), "success")
    return redirect(url_for("admin.companies"))


# ================================================================ 대시보드
@bp.route("/")
def dashboard():
    db = get_db()
    cid = _cid()
    month = date.today().strftime("%Y-%m")
    stats = db.execute(
        """SELECT
             (SELECT COUNT(*) FROM application a JOIN user u ON u.id=a.user_id
                WHERE u.company_id=? AND a.status IN ('SUBMITTED','REVIEWING')) AS pending,
             (SELECT COUNT(*) FROM application a JOIN user u ON u.id=a.user_id
                WHERE u.company_id=? AND a.status='SUPPLEMENT') AS supplement,
             (SELECT COUNT(*) FROM user WHERE company_id=? AND is_active=1 AND role='EMPLOYEE') AS employees,
             (SELECT COALESCE(SUM(l.amount),0) FROM point_ledger l JOIN user u ON u.id=l.user_id
                WHERE u.company_id=? AND l.tx_type='EVENT_PAY' AND substr(l.created_at,1,7)=?) AS event_pay""",
        (cid, cid, cid, cid, month)).fetchone()
    pending = db.execute(S.APP_SELECT + " WHERE u.company_id=? AND a.status IN ('SUBMITTED','REVIEWING')"
                                        " ORDER BY a.submitted_at LIMIT 8", (cid,)).fetchall()
    locked = db.execute("SELECT * FROM user WHERE company_id=? AND locked_until > ? ORDER BY locked_until",
                        (cid, now_str())).fetchall()
    return render_template("admin/dashboard.html", stats=stats, pending=pending, locked=locked,
                           event_limit=S.event_limit(db, cid))


# ================================================================ 조직원
def _departments():
    return get_db().execute("SELECT * FROM department WHERE company_id=? ORDER BY name", (_cid(),)).fetchall()


def _other_active_admins(db, user_id):
    return db.execute("SELECT COUNT(*) FROM user WHERE role='ADMIN' AND is_active=1 AND id != ?",
                      (user_id,)).fetchone()[0]


def _read_user_form(is_new, company_id):
    f = request.form
    data = {
        "emp_no": f.get("emp_no", "").strip(),
        "name": f.get("name", "").strip(),
        "department_id": S.parse_int(f.get("department_id")),
        "position": f.get("position", "").strip() or None,
        "email": f.get("email", "").strip() or None,
        "phone": f.get("phone", "").strip() or None,
        "hire_date": f.get("hire_date") or None,
        "role": f.get("role", "EMPLOYEE"),
        "is_active": 1 if f.get("is_active", "1") == "1" else 0,
    }
    errors = []
    if is_new:
        if not EMP_NO_RE.match(data["emp_no"]):
            errors.append("사번은 영문·숫자·-·_ 2~20자로 입력해 주세요.")
        elif get_db().execute("SELECT 1 FROM user WHERE emp_no=?", (data["emp_no"],)).fetchone():
            errors.append("이미 등록된 사번입니다.")
    if not data["name"]:
        errors.append("이름을 입력해 주세요.")
    if data["role"] not in S.ROLE_LABELS:
        errors.append("역할을 선택해 주세요.")
    if data["department_id"] and not get_db().execute(
            "SELECT 1 FROM department WHERE id=? AND company_id=?", (data["department_id"], company_id)).fetchone():
        errors.append("부서를 다시 선택해 주세요.")
    if data["hire_date"] and S.parse_date(data["hire_date"]) is None:
        errors.append("입사일 형식이 올바르지 않습니다.")
    if data["email"] and not EMAIL_RE.match(data["email"]):
        errors.append("이메일 형식이 올바르지 않습니다.")
    return data, errors


@bp.route("/users")
def users():
    q = request.args.get("q", "").strip()
    dept = S.parse_int(request.args.get("dept"))
    state = request.args.get("state", "active")
    sql = """SELECT u.*, d.name AS dept_name FROM user u
             LEFT JOIN department d ON d.id=u.department_id WHERE u.company_id=?"""
    params = [_cid()]
    if q:
        sql += " AND (u.name LIKE ? OR u.emp_no LIKE ?)"
        params += [f"%{q}%", f"%{q}%"]
    if dept:
        sql += " AND u.department_id=?"
        params.append(dept)
    if state == "active":
        sql += " AND u.is_active=1"
    elif state == "inactive":
        sql += " AND u.is_active=0"
    sql += " ORDER BY u.is_active DESC, u.emp_no"
    db = get_db()
    rows, pager = S.paginate(db, sql, params)
    pending = S.pending_reset_requests(db)
    requests = []
    if pending:
        marks = ",".join("?" * len(pending))
        for u in db.execute(f"""SELECT u.id, u.emp_no, u.name, d.name AS dept_name FROM user u
                                LEFT JOIN department d ON d.id=u.department_id
                                WHERE u.company_id=? AND u.emp_no IN ({marks}) ORDER BY u.emp_no""",
                            (_cid(), *pending)).fetchall():
            requests.append({**dict(u), "at": pending[u["emp_no"]]})
    return render_template("admin/users.html", rows=rows, pager=pager, q=q, dept=dept, state=state,
                           departments=_departments(), now=now_str(), reset_requests=requests,
                           pending_emp=set(pending))


@bp.route("/users/new", methods=["GET", "POST"])
def user_new():
    if request.method == "POST":
        data, errors = _read_user_form(is_new=True, company_id=_cid())
        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("admin/user_form.html", u=data, is_new=True,
                                   departments=_departments()), 400
        db = get_db()
        db.execute(
            """INSERT INTO user (emp_no, name, department_id, position, email, phone, hire_date, role,
                                 password_hash, must_change_pw, is_active, company_id)
               VALUES (?,?,?,?,?,?,?,?,?,1,1,?)""",
            (data["emp_no"], data["name"], data["department_id"], data["position"], data["email"],
             data["phone"], data["hire_date"], data["role"],
             generate_password_hash(current_app.config["INITIAL_PASSWORD"]), _cid()))
        audit("USER_CREATE", data["emp_no"], f"{g.company['name']} / {data['name']} / {data['role']}")
        flash(f"{data['name']}님을 {g.company['name']}에 등록했습니다. 초기 비밀번호는 "
              f"{current_app.config['INITIAL_PASSWORD']}이며 첫 로그인 때 변경해야 합니다.", "success")
        return redirect(url_for("admin.users"))
    return render_template("admin/user_form.html", u={"role": "EMPLOYEE", "is_active": 1}, is_new=True,
                           departments=_departments())


def _get_user(user_id):
    u = get_db().execute("SELECT * FROM user WHERE id=?", (user_id,)).fetchone()
    if u is None:
        abort(404)
    return u


@bp.route("/users/<int:user_id>/edit", methods=["GET", "POST"])
def user_edit(user_id):
    u = _get_user(user_id)
    _use_company(u["company_id"])
    if request.method == "POST":
        data, errors = _read_user_form(is_new=False, company_id=u["company_id"])
        data["emp_no"] = u["emp_no"]          # 사번은 바꿀 수 없다
        losing_admin = u["role"] == "ADMIN" and u["is_active"] and (
            data["role"] != "ADMIN" or not data["is_active"])
        db = get_db()
        if losing_admin and _other_active_admins(db, u["id"]) == 0:
            errors.append("마지막 남은 관리자는 직원으로 바꾸거나 비활성화할 수 없습니다.")
        if u["id"] == g.user["id"] and not data["is_active"]:
            errors.append("본인 계정은 비활성화할 수 없습니다.")
        if errors:
            for e in errors:
                flash(e, "error")
            data["id"] = u["id"]
            return render_template("admin/user_form.html", u=data, is_new=False,
                                   departments=_departments()), 400
        db.execute(
            """UPDATE user SET name=?, department_id=?, position=?, email=?, phone=?, hire_date=?,
                      role=?, is_active=? WHERE id=?""",
            (data["name"], data["department_id"], data["position"], data["email"], data["phone"],
             data["hire_date"], data["role"], data["is_active"], u["id"]))
        if data["role"] != u["role"]:
            audit("ROLE_CHANGE", u["emp_no"], f"{u['role']} → {data['role']}", commit=False)
        if data["is_active"] != u["is_active"]:
            audit("USER_ACTIVATE" if data["is_active"] else "USER_DEACTIVATE", u["emp_no"], commit=False)
        audit("USER_UPDATE", u["emp_no"])
        flash("조직원 정보를 저장했습니다.", "success")
        return redirect(url_for("admin.users"))
    return render_template("admin/user_form.html", u=dict(u), is_new=False, departments=_departments())


@bp.post("/users/<int:user_id>/reset-password")
def user_reset_pw(user_id):
    u = _get_user(user_id)
    get_db().execute(
        "UPDATE user SET password_hash=?, must_change_pw=1, failed_count=0, locked_until=NULL WHERE id=?",
        (generate_password_hash(current_app.config["INITIAL_PASSWORD"]), u["id"]))
    audit("PW_RESET", u["emp_no"])
    flash(f"{u['name']}님의 비밀번호를 초기 비밀번호({current_app.config['INITIAL_PASSWORD']})로 "
          "초기화했습니다. 다음 로그인 때 변경해야 합니다.", "success")
    return redirect(request.referrer or url_for("admin.users"))


@bp.get("/reset-requests.json")
def reset_requests_feed():
    """오른쪽 아래 팝업 알림이 30초마다 불러가는 '비밀번호 초기화 요청' 목록."""
    items = []
    for r in S.reset_request_list(get_db()):
        items.append({
            "key": f"{r['emp_no']}|{r['at']}", "user_id": r["id"], "emp_no": r["emp_no"],
            "name": r["name"], "company": r["company_name"] or "", "dept": r["dept_name"] or "",
            "at": r["at"],
            "view_url": url_for("admin.switch_company", cid=r["company_id"],
                                next=url_for("admin.users", q=r["emp_no"])),
            "reset_url": url_for("admin.user_reset_pw", user_id=r["id"]),
        })
    resp = jsonify({"items": items})
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.post("/users/<int:user_id>/unlock")
def user_unlock(user_id):
    u = _get_user(user_id)
    get_db().execute("UPDATE user SET failed_count=0, locked_until=NULL WHERE id=?", (u["id"],))
    audit("ACCOUNT_UNLOCK", u["emp_no"])
    flash(f"{u['name']}님의 계정 잠금을 해제했습니다.", "success")
    return redirect(request.referrer or url_for("admin.users"))


CSV_HEADER = ["사번", "이름", "부서", "직급", "입사일", "이메일", "연락처", "역할"]


@bp.get("/users/import/sample.csv")
def users_import_sample():
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(CSV_HEADER)
    w.writerow(["E1001", "홍길동", "개발팀", "사원", "2024-03-02", "hong@example.com", "010-0000-0000", "직원"])
    return Response("﻿" + buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=users_sample.csv"})


@bp.post("/users/import")
def users_import():
    f = request.files.get("csv_file")
    if not f or not f.filename:
        flash("CSV 파일을 선택해 주세요.", "error")
        return redirect(url_for("admin.users"))
    raw = f.read(2 * 1024 * 1024)
    for enc in ("utf-8-sig", "cp949"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        flash("CSV 인코딩을 읽을 수 없습니다. UTF-8 또는 CP949로 저장해 주세요.", "error")
        return redirect(url_for("admin.users"))

    db = get_db()
    cid = _cid()
    reader = csv.DictReader(io.StringIO(text))
    missing = [h for h in ("사번", "이름") if h not in (reader.fieldnames or [])]
    if missing:
        flash(f"CSV 첫 줄에 {', '.join(missing)} 열이 없습니다. 예시 파일을 참고해 주세요.", "error")
        return redirect(url_for("admin.users"))

    role_map = {"관리자": "ADMIN", "ADMIN": "ADMIN", "직원": "EMPLOYEE", "EMPLOYEE": "EMPLOYEE", "": "EMPLOYEE"}
    pw_hash = generate_password_hash(current_app.config["INITIAL_PASSWORD"])
    created, row_errors, seen = 0, [], set()
    for line_no, row in enumerate(reader, start=2):
        row = {k: (v or "").strip() for k, v in row.items() if k}
        emp_no, name = row.get("사번", ""), row.get("이름", "")
        role = role_map.get(row.get("역할", "")) or role_map.get(row.get("역할", "").upper())
        err = None
        if not EMP_NO_RE.match(emp_no):
            err = "사번 형식 오류"
        elif emp_no in seen or db.execute("SELECT 1 FROM user WHERE emp_no=?", (emp_no,)).fetchone():
            err = "이미 등록된 사번"
        elif not name:
            err = "이름 없음"
        elif row.get("입사일") and S.parse_date(row["입사일"]) is None:
            err = "입사일 형식 오류(YYYY-MM-DD)"
        elif row.get("이메일") and not EMAIL_RE.match(row["이메일"]):
            err = "이메일 형식 오류"
        elif role is None:
            err = "역할은 직원 또는 관리자"
        if err:
            row_errors.append(f"{line_no}행({emp_no or '-'}): {err}")
            continue
        dept_id = None
        if row.get("부서"):
            d = db.execute("SELECT id FROM department WHERE company_id=? AND name=?",
                           (cid, row["부서"])).fetchone()
            dept_id = d["id"] if d else db.execute(
                "INSERT INTO department (company_id, name) VALUES (?,?)", (cid, row["부서"])).lastrowid
        db.execute(
            """INSERT INTO user (emp_no, name, department_id, position, email, phone, hire_date, role,
                                 password_hash, must_change_pw, company_id) VALUES (?,?,?,?,?,?,?,?,?,1,?)""",
            (emp_no, name, dept_id, row.get("직급") or None, row.get("이메일") or None,
             row.get("연락처") or None, row.get("입사일") or None, role, pw_hash, cid))
        seen.add(emp_no)
        created += 1
    audit("USER_IMPORT", f.filename, f"{g.company['name']} 등록 {created}건, 오류 {len(row_errors)}건")
    flash(f"{g.company['name']}에 {created}명을 등록했습니다. "
          f"(초기 비밀번호 {current_app.config['INITIAL_PASSWORD']})", "success")
    for e in row_errors[:50]:
        flash(e, "error")
    return redirect(url_for("admin.users"))


# ================================================================ 가족관계 (경조 대상자)
def _read_csv_text(f):
    raw = f.read(2 * 1024 * 1024)
    for enc in ("utf-8-sig", "cp949"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return None


@bp.route("/family", methods=["GET", "POST"])
def family():
    db = get_db()
    cid = _cid()
    if request.method == "POST":       # 한 명 직접 등록
        f = request.form
        created, updated, _, errors = F.upsert(db, cid, [{
            "line": "입력", "emp_no": f.get("emp_no"), "relation": f.get("relation"), "name": f.get("name"),
            "birth_date": f.get("birth_date"), "hr_ref": f.get("hr_ref")}], "MANUAL")
        for e in errors:
            flash(e.replace("입력행", "입력값"), "error")
        if not errors:
            audit("FAMILY_ADD", f"{g.company['name']}/{f.get('emp_no')}", F.parse_relation(f.get("relation")))
            flash("가족을 등록했습니다." if created else "이미 등록된 가족이라 정보를 갱신했습니다.", "success")
        return redirect(url_for("admin.family", q=f.get("emp_no", "")))

    q = request.args.get("q", "").strip()
    state = request.args.get("state", "active")
    sql = """SELECT fm.*, u.emp_no, u.name AS user_name,
                    (SELECT COUNT(*) FROM application a WHERE a.beneficiary_id=fm.id AND a.status='APPROVED') AS paid_cnt,
                    (SELECT COALESCE(SUM(a.amount),0) FROM application a
                      WHERE a.beneficiary_id=fm.id AND a.status='APPROVED') AS paid_sum,
                    (SELECT COUNT(*) FROM application a WHERE a.beneficiary_id=fm.id
                      AND a.status IN ('SUBMITTED','REVIEWING','SUPPLEMENT')) AS pending_cnt
             FROM family_member fm JOIN user u ON u.id=fm.user_id WHERE fm.company_id=?"""
    params = [cid]
    if state == "active":
        sql += " AND fm.is_active=1"
    elif state == "inactive":
        sql += " AND fm.is_active=0"
    if q:
        sql += " AND (u.emp_no LIKE ? OR u.name LIKE ? OR fm.name LIKE ?)"
        params += [f"%{q}%"] * 3
    sql += " ORDER BY u.emp_no, fm.id"
    rows, pager = S.paginate(db, sql, params)
    return render_template("admin/family.html", rows=rows, pager=pager, q=q, state=state,
                           relations=F.FAMILY_RELATIONS, R=R, source_labels=F.SOURCE_LABELS,
                           hr_provider=F.hr_provider_name())


@bp.post("/family/<int:member_id>/toggle")
def family_toggle(member_id):
    db = get_db()
    m = db.execute("SELECT * FROM family_member WHERE id=? AND company_id=?", (member_id, _cid())).fetchone()
    if m is None:
        abort(404)
    new = 0 if m["is_active"] else 1
    db.execute("UPDATE family_member SET is_active=?, updated_at=datetime('now','localtime') WHERE id=?",
               (new, member_id))
    audit("FAMILY_ACTIVATE" if new else "FAMILY_DEACTIVATE", f"family_member:{member_id}")
    flash("가족 등록을 다시 사용합니다." if new else
          "가족 등록을 해제했습니다. 지난 신청·지급 이력은 그대로 남습니다.", "success")
    return redirect(request.referrer or url_for("admin.family"))


@bp.get("/family/import/sample.csv")
def family_import_sample():
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(F.CSV_HEADER)
    w.writerow(["E1001", "배우자", "김하나", "1992-05-01", "F-0001"])
    w.writerow(["E1001", "배우자 부모", "김부친", "1960-02-03", "F-0002"])
    return Response("﻿" + buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=family_sample.csv"})


@bp.post("/family/import")
def family_import():
    f = request.files.get("csv_file")
    if not f or not f.filename:
        flash("CSV 파일을 선택해 주세요.", "error")
        return redirect(url_for("admin.family"))
    text = _read_csv_text(f)
    if text is None:
        flash("CSV 인코딩을 읽을 수 없습니다. UTF-8 또는 CP949로 저장해 주세요.", "error")
        return redirect(url_for("admin.family"))
    reader = csv.DictReader(io.StringIO(text))
    missing = [h for h in ("사번", "관계", "이름") if h not in (reader.fieldnames or [])]
    if missing:
        flash(f"CSV 첫 줄에 {', '.join(missing)} 열이 없습니다. 예시 파일을 참고해 주세요.", "error")
        return redirect(url_for("admin.family"))
    rows = []
    for line_no, row in enumerate(reader, start=2):
        row = {k: (v or "").strip() for k, v in row.items() if k}
        rows.append({"line": line_no, "emp_no": row.get("사번"), "relation": row.get("관계"),
                     "name": row.get("이름"), "birth_date": row.get("생년월일"), "hr_ref": row.get("인사번호")})
    db = get_db()
    created, updated, removed, errors = F.upsert(db, _cid(), rows, "CSV",
                                                 deactivate_missing=request.form.get("replace") == "1")
    audit("FAMILY_IMPORT", f.filename,
          f"{g.company['name']} 추가 {created}, 갱신 {updated}, 해제 {removed}, 오류 {len(errors)}")
    flash(f"가족 {created}명을 추가하고 {updated}명을 갱신했습니다." + (f" {removed}명은 해제했습니다." if removed else ""),
          "success")
    for e in errors[:50]:
        flash(e, "error")
    return redirect(url_for("admin.family"))


@bp.post("/family/sync")
def family_sync():
    db = get_db()
    try:
        created, updated, removed, errors = F.sync_from_hr(db, _cid())
    except F.HRNotConfigured as e:
        flash(str(e), "error")
        return redirect(url_for("admin.family"))
    audit("FAMILY_SYNC", g.company["name"], f"추가 {created}, 갱신 {updated}, 해제 {removed}, 오류 {len(errors)}")
    flash(f"인사 시스템에서 가족 {created}명 추가, {updated}명 갱신, {removed}명 해제했습니다.", "success")
    for e in errors[:50]:
        flash(e, "error")
    return redirect(url_for("admin.family"))


# ================================================================ 부서
def _get_dept(dept_id):
    d = get_db().execute("SELECT * FROM department WHERE id=? AND company_id=?", (dept_id, _cid())).fetchone()
    if d is None:
        abort(404)
    return d


@bp.route("/departments", methods=["GET", "POST"])
def departments():
    db = get_db()
    cid = _cid()
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        if not name:
            flash("부서명을 입력해 주세요.", "error")
        elif db.execute("SELECT 1 FROM department WHERE company_id=? AND name=?", (cid, name)).fetchone():
            flash("이미 있는 부서명입니다.", "error")
        else:
            db.execute("INSERT INTO department (company_id, name) VALUES (?,?)", (cid, name))
            audit("DEPT_CREATE", f"{g.company['name']}/{name}")
            flash("부서를 추가했습니다.", "success")
        return redirect(url_for("admin.departments"))
    rows = db.execute(
        """SELECT d.*, (SELECT COUNT(*) FROM user u WHERE u.department_id=d.id AND u.is_active=1) AS members,
                  (SELECT COUNT(*) FROM user u WHERE u.department_id=d.id) AS all_members
           FROM department d WHERE d.company_id=? ORDER BY d.name""", (cid,)).fetchall()
    return render_template("admin/departments.html", rows=rows)


@bp.post("/departments/<int:dept_id>/update")
def department_update(dept_id):
    _get_dept(dept_id)
    db = get_db()
    name = request.form.get("name", "").strip()
    if not name:
        flash("부서명을 입력해 주세요.", "error")
    elif db.execute("SELECT 1 FROM department WHERE company_id=? AND name=? AND id!=?",
                    (_cid(), name, dept_id)).fetchone():
        flash("이미 있는 부서명입니다.", "error")
    else:
        db.execute("UPDATE department SET name=? WHERE id=?", (name, dept_id))
        audit("DEPT_UPDATE", str(dept_id), name)
        flash("부서명을 바꿨습니다.", "success")
    return redirect(url_for("admin.departments"))


@bp.post("/departments/<int:dept_id>/delete")
def department_delete(dept_id):
    d = _get_dept(dept_id)
    db = get_db()
    if db.execute("SELECT 1 FROM user WHERE department_id=?", (dept_id,)).fetchone():
        flash("소속 직원(퇴사자 포함)이 있는 부서는 삭제할 수 없습니다.", "error")
    else:
        db.execute("DELETE FROM department WHERE id=?", (dept_id,))
        audit("DEPT_DELETE", f"{g.company['name']}/{d['name']}")
        flash("부서를 삭제했습니다.", "success")
    return redirect(url_for("admin.departments"))


# ================================================================ 신청 검토
# 신청 목록 보기 방법: 정렬 키 → (이름, ORDER BY)
APP_SORTS = {
    "submitted": ("신청순 (먼저 낸 것부터)", "a.submitted_at ASC, a.id ASC"),
    "recent": ("최신 신청순", "a.submitted_at DESC, a.id DESC"),
    "event": ("발생일순", "a.event_date ASC, a.id ASC"),
    "amount": ("금액 큰 순", "a.amount DESC, a.id ASC"),
}
# 묶어 보기: 키 → (이름, 묶는 값 SQL, 행에서 묶음 이름 꺼내기)
APP_GROUPS = {
    "": ("묶지 않음", None, None),
    "company": ("고객사별", "c.name", lambda r: r["company_name"] or "-"),
    "status": ("상태별", "a.status", lambda r: S.STATUS_LABELS[r["status"]]),
    "benefit": ("복리후생 종류별", "p.benefit_type", lambda r: r["benefit_type"] or "-"),
    "category": ("지원 항목별", "p.category", lambda r: r["category"] or "-"),
    "dept": ("부서별", "d.name", lambda r: r["dept_name"] or "-"),
}


@bp.route("/applications")
def applications():
    status = request.args.get("status", "pending")
    dept = S.parse_int(request.args.get("dept"))
    date_from = request.args.get("from", "")
    date_to = request.args.get("to", "")
    sort = request.args.get("sort", "submitted")
    sort = sort if sort in APP_SORTS else "submitted"
    group = request.args.get("group", "")
    group = group if group in APP_GROUPS else ""
    # 범위: 지금 탭의 고객사만, 또는 모든 고객사 (고객사별로 묶으면 자동으로 전체)
    scope = "all" if request.args.get("scope") == "all" or group == "company" else "company"
    sql = S.APP_SELECT + " WHERE a.status != 'DRAFT' AND a.app_type='EVENT'"
    params = []
    if scope == "company":
        sql += " AND u.company_id=?"
        params.append(_cid())
    if status == "pending":
        sql += " AND a.status IN ('SUBMITTED','REVIEWING')"
    elif status in S.STATUS_LABELS:
        sql += " AND a.status=?"
        params.append(status)
    if dept and scope == "company":
        sql += " AND u.department_id=?"
        params.append(dept)
    if S.parse_date(date_from):
        sql += " AND substr(a.submitted_at,1,10) >= ?"
        params.append(date_from)
    if S.parse_date(date_to):
        sql += " AND substr(a.submitted_at,1,10) <= ?"
        params.append(date_to)
    group_sql = APP_GROUPS[group][1]
    sql += " ORDER BY " + (f"{group_sql} ASC, " if group_sql else "") + APP_SORTS[sort][1]
    rows, pager = S.paginate(get_db(), sql, params)
    groups = []
    label_of = APP_GROUPS[group][2]
    for r in rows:
        name = label_of(r) if label_of else ""
        if not groups or groups[-1][0] != name:
            groups.append((name, []))
        groups[-1][1].append(r)
    db = get_db()
    count_sql = ("SELECT a.status, COUNT(*) AS n FROM application a JOIN user u ON u.id=a.user_id"
                 " WHERE a.app_type='EVENT'" + (" AND u.company_id=?" if scope == "company" else "") + " GROUP BY a.status")
    status_counts = {r["status"]: r["n"] for r in db.execute(count_sql, (_cid(),) if scope == "company" else ())}
    return render_template("admin/applications.html", rows=rows, groups=groups, pager=pager, status=status,
                           returns=S.return_history(db, [r["id"] for r in rows]), status_counts=status_counts,
                           dept=dept, date_from=date_from, date_to=date_to, sort=sort, group=group, scope=scope,
                           sorts=APP_SORTS, group_options=APP_GROUPS, departments=_departments())


def _event_usage_for(db, row):
    year = int(row["event_date"][:4]) if row["event_date"] else date.today().year
    return S.event_usage(db, row["user_id"], year, exclude_app_id=row["id"])


def _rule_check(db, row):
    """신청 1건의 규정 점검 결과 (관리자용: 다른 직원 신청 이력까지)."""
    if row["app_type"] != "EVENT" or not row["policy_id"]:
        return []
    rule = db.execute("SELECT * FROM event_policy WHERE id=?", (row["policy_id"],)).fetchone()
    user = db.execute("SELECT * FROM user WHERE id=?", (row["user_id"],)).fetchone()
    return E.check(db, user, rule, row["beneficiary_relation"], row["beneficiary_id"], row["partner_id"],
                   row["event_date"], row["id"], for_admin=True)


def _get_app(app_id):
    row = get_db().execute(S.APP_SELECT + " WHERE a.id=?", (app_id,)).fetchone()
    if row is None or row["status"] == "DRAFT":
        abort(404)
    return row


@bp.route("/applications/<int:app_id>")
def application_detail(app_id):
    row = _get_app(app_id)
    _use_company(row["company_id"])
    db = get_db()
    attachments = db.execute("SELECT * FROM attachment WHERE application_id=? ORDER BY id",
                             (app_id,)).fetchall()
    live = [a for a in attachments if not a["deleted_at"]]
    history = db.execute(
        S.APP_SELECT + " WHERE a.user_id=? AND a.id != ? AND a.status != 'DRAFT' ORDER BY a.id DESC LIMIT 10",
        (row["user_id"], app_id)).fetchall()
    db.execute("UPDATE notification SET is_read=1 WHERE user_id=? AND link=?",
               (g.user["id"], url_for("admin.application_detail", app_id=app_id)))
    db.commit()
    if row["app_type"] == "EVENT":
        usage = _event_usage_for(db, row)
        exceeds = usage["approved"] + row["amount"] > usage["limit"]
    else:   # 복지포인트를 없애기 전에 들어온 신청
        usage = S.welfare_usage(db, row["user_id"], exclude_app_id=row["id"])
        exceeds = row["amount"] > usage["limit"]
    deadline = current_app.config["EVENT_DEADLINE_DAYS"]
    rules = _rule_check(db, row)
    partner = db.execute("SELECT name, birth_date FROM family_member WHERE id=?",
                         (row["partner_id"],)).fetchone() if row["partner_id"] else None
    return render_template("admin/application_detail.html", app=row, attachments=attachments,
                           rules=rules, rule_blocked=bool(E.blocked(rules)), partner=partner,
                           history=history, usage=usage, exceeds=exceeds,
                           decidable=row["status"] in S.DECIDABLE_STATUSES,
                           return_reasons=G.reason_options(row["required_docs"], usage["limit"], deadline),
                           returned=S.returned_files(db, app_id), ocr_enabled=O.enabled(),
                           return_hist=S.return_history(db, [app_id]).get(app_id, []),
                           draft=G.review_draft(row, usage, history, live, deadline, rules)
                           if row["app_type"] == "EVENT" else None)



@bp.post("/applications/<int:app_id>/review")
def application_review(app_id):
    _get_app(app_id)
    db = get_db()
    cur = db.execute("UPDATE application SET status='REVIEWING', reviewer_id=? WHERE id=? AND status='SUBMITTED'",
                     (g.user["id"], app_id))
    if cur.rowcount:
        audit("APP_REVIEW", f"application:{app_id}")
        flash("검토를 시작했습니다.", "success")
    else:
        db.rollback()
    return redirect(url_for("admin.application_detail", app_id=app_id))


@bp.post("/applications/<int:app_id>/decide")
def application_decide(app_id):
    row = _get_app(app_id)
    action = request.form.get("decision")
    reason, _ = G.mask_personal(request.form.get("reason", "").strip()[:1000])   # 사유에 개인번호를 남기지 않는다
    back = redirect(url_for("admin.application_detail", app_id=app_id))
    db = get_db()

    if row["status"] not in S.DECIDABLE_STATUSES:
        flash("이미 처리된 신청입니다.", "error")
        return back
    if action not in ("approve", "reject", "supplement"):
        abort(400)
    if action in ("reject", "supplement") and not reason:
        flash("반려·보완 요청은 사유를 꼭 입력해야 합니다.", "error")
        return back
    if action == "approve" and row["app_type"] != "EVENT":
        flash("복지포인트 신청은 더 이상 승인할 수 없습니다. 반려해 주세요.", "error")
        return back

    link = url_for("employee.application_detail", app_id=app_id)
    title = S.app_title(row)
    now = now_str()
    try:
        if action == "approve":
            blocks = E.blocked(_rule_check(db, row))
            if blocks:
                flash("규정 점검에서 지원할 수 없는 항목이 있어 승인할 수 없습니다: "
                      + " / ".join(b["detail"] for b in blocks) + " 반려하거나 규정표를 확인해 주세요.", "error")
                return back
            usage = _event_usage_for(db, row)
            if usage["approved"] + row["amount"] > usage["limit"]:
                flash(f"{S.OVER_LIMIT} {usage['year']}년 총 지원가능 금액 {usage['limit']:,}원 중 "
                      f"이미 {usage['approved']:,}원을 지원받아 {row['amount']:,}원을 승인하면 한도를 넘습니다. "
                      "반려하거나 한도를 조정해 주세요.", "error")
                return back
            cur = db.execute(
                """UPDATE application SET status='APPROVED', reviewer_id=?, reviewed_at=?, reject_reason=NULL
                   WHERE id=? AND status IN ('SUBMITTED','REVIEWING')""", (g.user["id"], now, app_id))
            if cur.rowcount != 1:
                raise RuntimeError("status changed")
            S.add_ledger(db, row["user_id"], row["amount"], "EVENT_PAY", app_id, title, g.user["id"])
            S.purge_attachments(db, app_id)          # 처리가 끝나면 증빙 원본은 바로 지운다
            S.notify(db, row["user_id"],
                     f"[승인] {title} 신청이 승인되어 {row['amount']:,}원이 지급됩니다.", link)
            audit("APP_APPROVE", f"application:{app_id}", f"{row['emp_no']} {row['amount']:,}원", commit=False)
            flash("승인했습니다. 지급 내역에 반영되었습니다.", "success")
        else:
            new_status = "REJECTED" if action == "reject" else "SUPPLEMENT"
            cur = db.execute(
                """UPDATE application SET status=?, reviewer_id=?, reviewed_at=?, reject_reason=?
                   WHERE id=? AND status IN ('SUBMITTED','REVIEWING')""",
                (new_status, g.user["id"], now, reason, app_id))
            if cur.rowcount != 1:
                raise RuntimeError("status changed")
            if new_status == "REJECTED":
                S.purge_attachments(db, app_id)
            label = S.STATUS_LABELS[new_status]
            S.notify(db, row["user_id"], f"[{label}] {title}: {reason}", link)
            audit("APP_REJECT" if action == "reject" else "APP_SUPPLEMENT", f"application:{app_id}", reason,
                  commit=False)
            flash(f"{label} 처리했습니다.", "success")
        db.commit()
    except RuntimeError:
        db.rollback()
        flash("다른 관리자가 먼저 처리했습니다. 화면을 새로고침해 주세요.", "error")
    return back


@bp.post("/applications/<int:app_id>/files/<int:att_id>/purge")
def attachment_purge(app_id, att_id):
    """담당자가 주민번호 노출 등을 발견했을 때: 원본을 바로 지우고 반송 내역에 사유만 남긴다."""
    row = _get_app(app_id)
    db = get_db()
    att = db.execute("SELECT * FROM attachment WHERE id=? AND application_id=? AND deleted_at IS NULL",
                     (att_id, app_id)).fetchone()
    if att is None:
        abort(404)
    reason = request.form.get("reason", "").strip()[:200] or "서류에 가려지지 않은 개인정보가 있어 담당자가 파일을 삭제했습니다."
    S.delete_attachment_file(att)
    db.execute("UPDATE attachment SET deleted_at=datetime('now','localtime'), stored_path='' WHERE id=?", (att_id,))
    S.save_returned(db, app_id, att["original_name"], reason, created_by=g.user["id"])
    audit("FILE_PURGE", f"application:{app_id}", f"{row['emp_no']} {att['original_name']}")
    flash("파일을 바로 삭제했습니다. 반송(보완 요청)으로 처리해 다시 올리도록 안내해 주세요.", "success")
    return redirect(url_for("admin.application_detail", app_id=app_id))


# ================================================================ 경조사 규정표
def _read_rule_form():
    """규정표 입력값. (값 dict, 오류 메시지 목록)"""
    f = request.form
    codes = [c for c in f.getlist("relations") if c in R.LABELS]
    max_count = S.parse_int(f.get("max_count"), 0)
    tenure = S.parse_int(f.get("min_tenure_months"), 0)
    benefit_type = f.get("benefit_type", "경조사").strip()
    amount_mode = f.get("amount_mode", "FIXED")
    rule = {
        "benefit_type": benefit_type if benefit_type in R.BENEFIT_NAMES else "기타",
        "amount_mode": amount_mode if amount_mode in R.AMOUNT_MODES else "FIXED",
        "category": f.get("category", "").strip()[:30],
        "relations": R.join_codes(codes),
        "amount": S.parse_int(f.get("amount"), 0),
        "required_docs": f.get("required_docs", "").strip()[:300],
        "max_count": max_count if max_count > 0 else None,
        "min_tenure_months": tenure if tenure > 0 else None,
        "article_ref": f.get("article_ref", "").strip()[:100] or None,
    }
    rule["target"] = R.relations_label(rule["relations"])
    errors = []
    if not rule["category"]:
        errors.append("지원 항목 이름을 입력해 주세요.")
    if not codes:
        errors.append("지원 대상 관계를 1개 이상 골라 주세요.")
    if rule["amount"] <= 0:
        errors.append("지원 금액(실비는 한도)을 1 이상 입력해 주세요.")
    return rule, errors


@bp.route("/policies", methods=["GET", "POST"])
def policies():
    db = get_db()
    cid = _cid()
    if request.method == "POST":
        rule, errors = _read_rule_form()
        for e in errors:
            flash(e, "error")
        if not errors:
            db.execute("""INSERT INTO event_policy (company_id, benefit_type, category, target, amount, amount_mode,
                                                    required_docs, relations, max_count, min_tenure_months,
                                                    article_ref)
                          VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                       (cid, rule["benefit_type"], rule["category"], rule["target"], rule["amount"],
                        rule["amount_mode"], rule["required_docs"], rule["relations"], rule["max_count"],
                        rule["min_tenure_months"], rule["article_ref"]))
            audit("POLICY_CREATE", f"{g.company['name']}/{rule['benefit_type']}/{rule['category']}/{rule['target']}",
                  R.amount_label(rule))
            flash("규정 항목을 추가했습니다.", "success")
        return redirect(url_for("admin.policies"))
    rows = db.execute("SELECT * FROM event_policy WHERE company_id=? ORDER BY is_active DESC, category, id",
                      (cid,)).fetchall()
    rows = sorted((R.rule_view(r) for r in rows), key=lambda r: R.benefit_order(r["benefit_type"]))
    docs = db.execute("SELECT * FROM regulation_doc WHERE company_id=? ORDER BY id DESC", (cid,)).fetchall()
    return render_template("admin/policies.html", rows=rows, groups=R.by_type(rows),
                           benefit_types=R.BENEFIT_TYPES, amount_modes=R.AMOUNT_MODES,
                           event_limit=S.event_limit(db, cid), relation_groups=R.grouped(),
                           docs=docs, current_doc=next((d for d in docs if d["is_current"]), None))


@bp.post("/settings/event-limit")
def event_limit_update():
    db = get_db()
    cid = _cid()
    new = S.parse_int(request.form.get("limit"), 0)
    if new <= 0:
        flash("연간 총 지원가능 금액을 1 이상 입력해 주세요.", "error")
    else:
        old = S.event_limit(db, cid)
        S.set_setting(db, S.limit_key(cid), new)
        audit("LIMIT_UPDATE", f"{g.company['name']}/EVENT_ANNUAL_LIMIT", f"{old:,}원 → {new:,}원")
        flash(f"{g.company['name']} 직원 1인당 연간 복리후생 총 지원가능 금액을 {new:,}원으로 바꿨습니다.", "success")
    return redirect(url_for("admin.policies"))


@bp.post("/policies/<int:policy_id>/update")
def policy_update(policy_id):
    db = get_db()
    p = db.execute("SELECT * FROM event_policy WHERE id=? AND company_id=?", (policy_id, _cid())).fetchone()
    if p is None:
        abort(404)
    is_active = 1 if request.form.get("is_active") == "1" else 0
    if request.form.get("full") == "1":
        # 규정표 한 줄 전체 수정 (구분·관계·조건·근거 조항까지)
        rule, errors = _read_rule_form()
        if errors:
            for e in errors:
                flash(e, "error")
            return redirect(url_for("admin.policies"))
        db.execute("""UPDATE event_policy SET benefit_type=?, category=?, target=?, relations=?, amount=?,
                             amount_mode=?, required_docs=?, max_count=?, min_tenure_months=?, article_ref=?,
                             is_active=? WHERE id=?""",
                   (rule["benefit_type"], rule["category"], rule["target"], rule["relations"], rule["amount"],
                    rule["amount_mode"], rule["required_docs"], rule["max_count"], rule["min_tenure_months"],
                    rule["article_ref"], is_active, policy_id))
        amount, label = rule["amount"], f"{rule['category']}/{rule['target']}"
    else:
        amount = S.parse_int(request.form.get("amount"), 0)
        if amount <= 0:
            flash("지원 금액을 1 이상 입력해 주세요.", "error")
            return redirect(url_for("admin.policies"))
        db.execute("UPDATE event_policy SET amount=?, required_docs=?, is_active=? WHERE id=?",
                   (amount, request.form.get("required_docs", "").strip(), is_active, policy_id))
        label = f"{p['category']}/{p['target']}"
    audit("POLICY_UPDATE", f"{g.company['name']}/{label}",
          f"{p['amount']:,}원 → {amount:,}원, {'사용' if is_active else '중지'}")
    flash("규정 항목을 저장했습니다. 이미 접수된 신청 금액은 바뀌지 않습니다.", "success")
    return redirect(url_for("admin.policies"))


@bp.post("/regulations/upload")
def regulation_upload():
    """회사 규정 원문(PDF)을 올리면 그 회사의 '현재 규정'이 된다. 예전 판은 이력으로 남는다."""
    db = get_db()
    cid = _cid()
    f = request.form
    title = f.get("title", "").strip()[:100]
    items, errors = S.read_uploads([request.files.get("file")])
    if not errors and (not items or items[0]["ext"] != "pdf"):
        errors.append("규정 문서는 PDF 파일로 올려 주세요.")
    if not title:
        errors.append("규정 이름을 입력해 주세요.")
    eff = f.get("effective_date") or None
    if eff and S.parse_date(eff) is None:
        errors.append("시행일 형식이 올바르지 않습니다.")
    if errors:
        for e in errors:
            flash(e, "error")
        return redirect(url_for("admin.policies"))
    R.save_doc(db, cid, items[0], title, f.get("version", "").strip()[:30] or None, eff, g.user["id"])
    audit("REGULATION_UPLOAD", f"{g.company['name']}/{title}", items[0]["name"])
    flash("규정 문서를 올렸습니다. 직원 신청 화면에서 바로 볼 수 있습니다.", "success")
    return redirect(url_for("admin.policies"))


# ================================================================ 통계
def _year_arg():
    y = S.parse_int(request.args.get("year"), date.today().year)
    return y if 2000 <= y <= 2100 else date.today().year


@bp.route("/reports")
def reports():
    db = get_db()
    cid = _cid()
    year = _year_arg()
    ys = str(year)
    monthly = {m: {"cnt": 0, "total": 0} for m in range(1, 13)}
    for r in db.execute(
            """SELECT CAST(substr(a.reviewed_at,6,2) AS INTEGER) AS m, COUNT(*) AS cnt, SUM(a.amount) AS total
               FROM application a JOIN user u ON u.id=a.user_id
               WHERE u.company_id=? AND a.app_type='EVENT' AND a.status='APPROVED' AND substr(a.reviewed_at,1,4)=?
               GROUP BY m""", (cid, ys)):
        monthly[r["m"]] = {"cnt": r["cnt"], "total": r["total"]}
    by_dept = db.execute(
        """SELECT COALESCE(d.name,'(부서 없음)') AS dept, COUNT(*) AS event_cnt,
                  COALESCE(SUM(a.amount),0) AS event_sum
           FROM application a JOIN user u ON u.id=a.user_id LEFT JOIN department d ON d.id=u.department_id
           WHERE u.company_id=? AND a.app_type='EVENT' AND a.status='APPROVED' AND substr(a.reviewed_at,1,4)=?
           GROUP BY dept ORDER BY dept""", (cid, ys)).fetchall()
    by_kind = db.execute(
        """SELECT p.category || '(' || p.target || ')' AS kind, COUNT(*) AS cnt, SUM(a.amount) AS total
           FROM application a JOIN user u ON u.id=a.user_id LEFT JOIN event_policy p ON p.id=a.policy_id
           WHERE u.company_id=? AND a.app_type='EVENT' AND a.status='APPROVED' AND substr(a.reviewed_at,1,4)=?
           GROUP BY kind ORDER BY total DESC""", (cid, ys)).fetchall()
    return render_template("admin/reports.html", year=year, monthly=monthly, by_dept=by_dept,
                           by_kind=by_kind, this_year=date.today().year)


def _csv_safe(value):
    """엑셀 수식 주입 방지."""
    s = "" if value is None else str(value)
    return "'" + s if s[:1] in ("=", "+", "-", "@") else s


@bp.get("/reports/export.csv")
def reports_export():
    year = _year_arg()
    rows = get_db().execute(
        S.APP_SELECT + """ WHERE u.company_id=? AND a.app_type='EVENT' AND a.status='APPROVED'
                           AND substr(a.reviewed_at,1,4)=? ORDER BY a.reviewed_at""",
        (_cid(), str(year))).fetchall()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["회사", "신청번호", "사번", "이름", "부서", "구분", "발생일", "금액", "신청일", "승인일", "승인자"])
    for r in rows:
        w.writerow([_csv_safe(v) for v in (
            r["company_name"], r["id"], r["emp_no"], r["user_name"], r["dept_name"],
            S.app_title(r).split(" · ", 1)[-1], r["event_date"], r["amount"], r["submitted_at"],
            r["reviewed_at"], r["reviewer_name"])])
    audit("REPORT_EXPORT", f"{g.company['name']}/{year}", f"{len(rows)}건")
    return Response("﻿" + buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=approved_{year}.csv"})


# ================================================================ 감사 로그 (모든 회사 공통)
@bp.route("/audit")
def audit_log():
    action = request.args.get("action", "").strip()
    q = request.args.get("q", "").strip()
    sql = """SELECT l.*, u.emp_no AS actor_emp, u.name AS actor_name FROM audit_log l
             LEFT JOIN user u ON u.id=l.actor_id WHERE 1=1"""
    params = []
    if action:
        sql += " AND l.action=?"
        params.append(action)
    if q:
        sql += " AND (l.target LIKE ? OR u.emp_no LIKE ? OR u.name LIKE ?)"
        params += [f"%{q}%"] * 3
    sql += " ORDER BY l.id DESC"
    db = get_db()
    rows, pager = S.paginate(db, sql, params)
    actions = [r[0] for r in db.execute("SELECT DISTINCT action FROM audit_log ORDER BY action")]
    return render_template("admin/audit.html", rows=rows, pager=pager, action=action, q=q, actions=actions)
