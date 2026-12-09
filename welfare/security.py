"""로그인 상태, 권한 데코레이터, CSRF, 비밀번호 정책, 감사 로그."""
import re
import secrets
from functools import wraps

from flask import abort, current_app, g, redirect, request, session, url_for
from werkzeug.security import check_password_hash

from .db import get_db

# 비밀번호 변경 전에도 접근할 수 있는 엔드포인트
_PW_CHANGE_ALLOWED = {"auth.change_password", "auth.logout", "static"}


def init_app(app):
    app.before_request(load_user)
    app.before_request(csrf_protect)
    app.before_request(force_password_change)
    app.after_request(security_headers)
    app.jinja_env.globals["csrf_token"] = csrf_token


# ---------------------------------------------------------------- 세션/사용자
def load_user():
    g.user = None
    uid = session.get("uid")
    if uid is None:
        return
    user = get_db().execute(
        """SELECT u.*, d.name AS dept_name, c.name AS company_name FROM user u
           LEFT JOIN department d ON d.id = u.department_id
           LEFT JOIN company c ON c.id = u.company_id WHERE u.id = ?""",
        (uid,),
    ).fetchone()
    # 비활성화되었거나 로그인 후 역할이 바뀌면 세션을 끊는다
    if user is None or not user["is_active"] or user["role"] != session.get("role"):
        session.clear()
        return
    session.permanent = True
    g.user = user


def force_password_change():
    if g.user is not None and g.user["must_change_pw"] and request.endpoint not in _PW_CHANGE_ALLOWED:
        return redirect(url_for("auth.change_password"))


def _current_path():
    return request.full_path.rstrip("?")


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("auth.login", next=_current_path()))
        return view(*args, **kwargs)
    return wrapped


def employee_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("auth.login", next=_current_path()))
        if g.user["role"] != "EMPLOYEE":
            if request.endpoint == "employee.dashboard":
                return redirect(url_for("admin.dashboard"))
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def admin_guard():
    """admin 블루프린트 전체에 적용되는 before_request."""
    if g.user is None:
        return redirect(url_for("auth.admin_login", next=_current_path()))
    if g.user["role"] != "ADMIN":
        abort(403)


def safe_next(target):
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return None


# ---------------------------------------------------------------- CSRF
def csrf_token():
    token = session.get("_csrf")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf"] = token
    return token


def csrf_protect():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token") or ""
        expected = session.get("_csrf") or ""
        if not expected or not secrets.compare_digest(sent, expected):
            abort(400, description="보안 토큰이 만료되었습니다. 페이지를 새로고침한 뒤 다시 시도해 주세요.")


def security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    return resp


# ---------------------------------------------------------------- 비밀번호 정책
def validate_new_password(pw, user):
    errors = []
    if len(pw) < 8:
        errors.append("비밀번호는 8자 이상이어야 합니다.")
    kinds = sum([
        bool(re.search(r"[A-Za-z]", pw)),
        bool(re.search(r"\d", pw)),
        bool(re.search(r"[^A-Za-z0-9]", pw)),
    ])
    if kinds < 2:
        errors.append("영문, 숫자, 특수문자 중 2종류 이상을 섞어야 합니다.")
    if pw == current_app.config["INITIAL_PASSWORD"]:
        errors.append("초기 비밀번호는 사용할 수 없습니다.")
    if pw.lower() == (user["emp_no"] or "").lower():
        errors.append("사번과 같은 비밀번호는 사용할 수 없습니다.")
    if check_password_hash(user["password_hash"], pw):
        errors.append("직전 비밀번호와 다른 비밀번호를 입력해 주세요.")
    return errors


# ---------------------------------------------------------------- 감사 로그
def audit(action, target=None, detail=None, actor_id=None, commit=True):
    db = get_db()
    if actor_id is None and getattr(g, "user", None) is not None:
        actor_id = g.user["id"]
    db.execute(
        "INSERT INTO audit_log (actor_id, action, target, detail, ip) VALUES (?,?,?,?,?)",
        (actor_id, action, target, detail, request.remote_addr if request else None),
    )
    if commit:
        db.commit()
