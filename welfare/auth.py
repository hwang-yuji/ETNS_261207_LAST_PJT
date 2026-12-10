from datetime import datetime, timedelta

from flask import Blueprint, current_app, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .db import get_db, now_str
from .security import audit, login_required, safe_next, validate_new_password

bp = Blueprint("auth", __name__)

GENERIC_FAIL = "사번 또는 비밀번호가 올바르지 않습니다."


def home_for(user):
    return url_for("admin.dashboard") if user["role"] == "ADMIN" else url_for("employee.dashboard")


def _do_login(portal):
    """portal: 'EMPLOYEE' 또는 'ADMIN'. 화면별로 해당 역할만 로그인시킨다."""
    template = "auth/login.html"
    ctx = {"portal": portal}
    if g.user is not None:
        return redirect(home_for(g.user))
    if request.method == "GET":
        return render_template(template, **ctx)

    emp_no = request.form.get("emp_no", "").strip()
    password = request.form.get("password", "")
    ctx["emp_no"] = emp_no
    cfg = current_app.config
    db = get_db()
    user = db.execute("SELECT * FROM user WHERE emp_no = ?", (emp_no,)).fetchone()
    now = datetime.now()

    if user is None or not user["is_active"]:
        audit("LOGIN_FAIL", emp_no, "없는 사번 또는 비활성 계정", actor_id=user["id"] if user else None)
        flash(GENERIC_FAIL, "error")
        return render_template(template, **ctx), 401

    if user["locked_until"] and datetime.fromisoformat(user["locked_until"]) > now:
        audit("LOGIN_LOCKED", emp_no, "잠긴 계정 로그인 시도", actor_id=user["id"])
        flash(f"로그인 {cfg['LOGIN_MAX_FAIL']}회 실패로 계정이 잠겼습니다. "
              f"{user['locked_until'][11:16]} 이후 다시 시도하거나 관리자에게 잠금 해제를 요청하세요.", "error")
        return render_template(template, **ctx), 401

    if not check_password_hash(user["password_hash"], password):
        fails = user["failed_count"] + 1
        if fails >= cfg["LOGIN_MAX_FAIL"]:
            until = (now + timedelta(minutes=cfg["LOCK_MINUTES"])).strftime("%Y-%m-%d %H:%M:%S")
            db.execute("UPDATE user SET failed_count=0, locked_until=? WHERE id=?", (until, user["id"]))
            audit("LOGIN_FAIL", emp_no, f"{fails}회째 실패", actor_id=user["id"], commit=False)
            audit("ACCOUNT_LOCKED", emp_no, f"{until}까지 잠금", actor_id=user["id"])
            flash(f"로그인 {cfg['LOGIN_MAX_FAIL']}회 실패로 계정이 {cfg['LOCK_MINUTES']}분 동안 잠겼습니다.", "error")
        else:
            db.execute("UPDATE user SET failed_count=?, locked_until=NULL WHERE id=?", (fails, user["id"]))
            audit("LOGIN_FAIL", emp_no, f"{fails}회째 실패", actor_id=user["id"])
            flash(f"{GENERIC_FAIL} (남은 시도 {cfg['LOGIN_MAX_FAIL'] - fails}회)", "error")
        return render_template(template, **ctx), 401

    if user["role"] != portal:
        audit("LOGIN_WRONG_PORTAL", emp_no, f"{portal} 화면에서 {user['role']} 계정 로그인 시도", actor_id=user["id"])
        if portal == "ADMIN":
            flash("관리자 계정만 로그인할 수 있는 화면입니다. 직원 로그인 화면을 이용해 주세요.", "error")
        else:
            flash("관리자 계정은 관리자 로그인 화면을 이용해 주세요.", "error")
        return render_template(template, **ctx), 403

    db.execute("UPDATE user SET failed_count=0, locked_until=NULL WHERE id=?", (user["id"],))
    session.clear()                      # 세션 고정 공격 방지: 로그인 때 새로 발급
    session["uid"] = user["id"]
    session["role"] = user["role"]
    session.permanent = True
    audit("LOGIN_OK", emp_no, portal, actor_id=user["id"])

    if user["must_change_pw"]:
        flash("처음 로그인하셨거나 비밀번호가 초기화되었습니다. 새 비밀번호로 변경해 주세요.", "info")
        return redirect(url_for("auth.change_password"))
    return redirect(safe_next(request.args.get("next")) or home_for(user))


@bp.route("/login", methods=["GET", "POST"])
def login():
    return _do_login("EMPLOYEE")


@bp.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    return _do_login("ADMIN")


@bp.post("/logout")
def logout():
    role = g.user["role"] if g.user else "EMPLOYEE"
    if g.user:
        audit("LOGOUT", g.user["emp_no"])
    session.clear()
    flash("로그아웃했습니다.", "info")
    return redirect(url_for("auth.admin_login" if role == "ADMIN" else "auth.login"))


RESET_REQUESTS_PER_HOUR = 3


@bp.route("/password/forgot", methods=["GET", "POST"])
def forgot_password():
    """비밀번호 찾기: 사번·이름이 맞으면 관리자에게 초기화 요청을 보낸다.

    메일·문자 발송 없이도 안전하게: 비밀번호를 화면에 바로 바꿔 주지 않고, 담당자가 본인을 확인한 뒤
    초기화한다. 사번이 있는지 없는지 알 수 없게 결과 문구는 항상 같다.
    """
    if g.user is not None:
        return redirect(home_for(g.user))
    if request.method == "GET":
        return render_template("auth/forgot.html")
    emp_no = request.form.get("emp_no", "").strip()[:30]
    name = request.form.get("name", "").strip()[:30]
    if not emp_no or not name:
        flash("사번과 이름을 모두 입력해 주세요.", "error")
        return render_template("auth/forgot.html", emp_no=emp_no, name=name), 400
    now = datetime.now().timestamp()
    hits = [t for t in session.get("_pw_req", []) if now - t < 3600]
    if len(hits) >= RESET_REQUESTS_PER_HOUR:
        flash("요청이 너무 많습니다. 잠시 후 다시 시도하거나 담당자에게 직접 연락해 주세요.", "error")
        return render_template("auth/forgot.html", emp_no=emp_no, name=name), 429
    session["_pw_req"] = hits + [now]
    db = get_db()
    user = db.execute("SELECT u.*, c.name AS company_name FROM user u LEFT JOIN company c ON c.id=u.company_id"
                      " WHERE u.emp_no=? AND u.is_active=1 AND u.role='EMPLOYEE'", (emp_no,)).fetchone()
    if user is not None and user["name"].replace(" ", "") == name.replace(" ", ""):
        from . import services as S
        if not S.pending_reset_requests(db, [emp_no]):
            audit("PW_RESET_REQUEST", emp_no, f"{user['company_name'] or ''} {user['name']}".strip(),
                  actor_id=user["id"], commit=False)
            S.notify_admins(db, f"[비밀번호 초기화 요청] {user['company_name'] or ''} {user['name']}({emp_no})",
                            url_for("admin.users", q=emp_no))
            db.commit()
    else:
        audit("PW_RESET_REQUEST_FAIL", emp_no, "사번·이름 불일치 또는 없는 사번")
    return render_template("auth/forgot.html", done=True)


@bp.route("/password/change", methods=["GET", "POST"])
@login_required
def change_password():
    forced = bool(g.user["must_change_pw"])
    if request.method == "POST":
        current = request.form.get("current_password", "")
        new = request.form.get("new_password", "")
        confirm = request.form.get("new_password2", "")
        errors = []
        if not check_password_hash(g.user["password_hash"], current):
            errors.append("현재 비밀번호가 올바르지 않습니다.")
        elif new != confirm:
            errors.append("새 비밀번호와 확인 값이 다릅니다.")
        else:
            errors = validate_new_password(new, g.user)
        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("auth/change_password.html", forced=forced), 400

        db = get_db()
        db.execute(
            "UPDATE user SET password_hash=?, must_change_pw=0, pw_changed_at=? WHERE id=?",
            (generate_password_hash(new), now_str(), g.user["id"]),
        )
        audit("PW_CHANGE", g.user["emp_no"])
        flash("비밀번호를 변경했습니다.", "success")
        return redirect(home_for(g.user))
    return render_template("auth/change_password.html", forced=forced)
