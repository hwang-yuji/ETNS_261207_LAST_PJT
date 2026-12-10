"""경조사·복지포인트 관리 시스템 (Flask + SQLite / Supabase)."""
import logging
import os
import secrets
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from flask import Flask, g, render_template

from . import services as S
from .config import Config
from .db import get_db, init_db
from .security import init_app as init_security

ERROR_MESSAGES = {
    400: "잘못된 요청입니다.",
    403: "이 페이지에 접근할 권한이 없습니다.",
    404: "페이지를 찾을 수 없습니다.",
    413: "업로드한 파일이 너무 큽니다.",
    500: "일시적인 오류가 발생했습니다. 잠시 후 다시 시도해 주세요.",
}


def _load_secret_key(instance_dir):
    """SECRET_KEY는 코드에 두지 않는다. 환경변수 → instance/secret_key 파일(자동 생성) 순."""
    env_key = os.environ.get("WELFARE_SECRET_KEY")
    if env_key:
        return env_key
    key_file = Path(instance_dir) / "secret_key"
    if not key_file.exists():
        key_file.write_text(secrets.token_hex(32), encoding="utf-8")
    return key_file.read_text(encoding="utf-8").strip()


def create_app(overrides=None):
    app = Flask(__name__)
    app.config.from_object(Config)
    if overrides:
        app.config.update(overrides)

    # 날짜·시각은 한국 시간 기준 (Vercel 서버는 UTC로 동작)
    if hasattr(time, "tzset"):
        os.environ["TZ"] = "Asia/Seoul"
        time.tzset()

    # Vercel처럼 파일을 쓸 수 없는 서버: DB는 Supabase, 비밀키는 환경변수, 로그는 표준 출력
    serverless = bool(os.environ.get("VERCEL"))
    if not serverless:
        Path(app.config["INSTANCE_DIR"]).mkdir(parents=True, exist_ok=True)
        Path(app.config["UPLOAD_DIR"]).mkdir(parents=True, exist_ok=True)
    if not app.config.get("SECRET_KEY"):
        if serverless and not os.environ.get("WELFARE_SECRET_KEY"):
            raise RuntimeError("환경변수 WELFARE_SECRET_KEY가 필요합니다.")
        app.config["SECRET_KEY"] = _load_secret_key(app.config["INSTANCE_DIR"])

    init_db(app)
    init_security(app)

    from . import admin, auth, employee, faq
    app.register_blueprint(auth.bp)
    app.register_blueprint(faq.bp)
    app.register_blueprint(employee.bp)
    app.register_blueprint(admin.bp)

    # 템플릿 도우미
    app.jinja_env.globals.update(
        STATUS_LABELS=S.STATUS_LABELS, TYPE_LABELS=S.TYPE_LABELS, TX_LABELS=S.TX_LABELS,
        ROLE_LABELS=S.ROLE_LABELS, page_url=S.page_url,
    )
    static_dir = Path(app.static_folder)
    app.jinja_env.globals["BRAND_LOGO"] = next(
        (f for f in ("brand/etners-logo.svg", "brand/etners-logo.png") if (static_dir / f).exists()), None)
    app.jinja_env.filters["won"] = lambda v: f"{int(v or 0):,}"
    app.jinja_env.filters["app_title"] = S.app_title
    from .family import beneficiary_label, birth_year_label
    app.jinja_env.filters["beneficiary"] = beneficiary_label
    app.jinja_env.filters["birth_year"] = birth_year_label
    from .regulations import LABELS as _REL
    app.jinja_env.filters["relation_label"] = lambda code: _REL.get(code, code or "")

    @app.context_processor
    def badges():
        user = getattr(g, "user", None)
        if user is None:
            return {}
        db = get_db()
        unread = db.execute("SELECT COUNT(*) FROM notification WHERE user_id=? AND is_read=0",
                            (user["id"],)).fetchone()[0]
        pending = 0
        company = getattr(g, "company", None)       # 관리자 화면에서 고른 회사
        if user["role"] == "ADMIN" and company is not None:
            pending = g.company_pending.get(company["id"], 0)
        cid = company["id"] if user["role"] == "ADMIN" and company is not None else user["company_id"]
        return {"unread_count": unread, "pending_count": pending, "hr_contact": S.hr_contact(db, cid)}

    def handle_error(err):
        code = getattr(err, "code", 500) or 500
        desc = getattr(err, "description", None) if code == 400 else None
        return render_template("error.html", code=code,
                               message=desc or ERROR_MESSAGES.get(code, ERROR_MESSAGES[500])), code

    for code in ERROR_MESSAGES:
        app.register_error_handler(code, handle_error)

    if not app.testing:
        if serverless:
            handler = logging.StreamHandler()
        else:
            handler = RotatingFileHandler(Path(app.config["INSTANCE_DIR"]) / "app.log",
                                          maxBytes=1_000_000, backupCount=5, encoding="utf-8")
        handler.setLevel(logging.WARNING)
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        app.logger.addHandler(handler)

    return app
