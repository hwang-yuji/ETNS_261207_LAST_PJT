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
