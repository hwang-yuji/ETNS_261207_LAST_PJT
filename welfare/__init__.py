"""경조사·복지포인트 관리 시스템 (Flask + SQLite)."""
import logging
import os
import secrets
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

    Path(app.config["INSTANCE_DIR"]).mkdir(parents=True, exist_ok=True)
    Path(app.config["UPLOAD_DIR"]).mkdir(parents=True, exist_ok=True)
    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = _load_secret_key(app.config["INSTANCE_DIR"])

    init_db(app)
    init_security(app)

    from . import admin, auth, employee
    app.register_blueprint(auth.bp)
    app.register_blueprint(employee.bp)
    app.register_blueprint(admin.bp)

    # 템플릿 도우미
    app.jinja_env.globals.update(
        STATUS_LABELS=S.STATUS_LABELS, TYPE_LABELS=S.TYPE_LABELS, TX_LABELS=S.TX_LABELS,
        ROLE_LABELS=S.ROLE_LABELS, page_url=S.page_url,
    )
    app.jinja_env.filters["won"] = lambda v: f"{int(v or 0):,}"
    app.jinja_env.filters["app_title"] = S.app_title

    @app.context_processor
    def badges():
        user = getattr(g, "user", None)
        if user is None:
            return {}
        db = get_db()
        unread = db.execute("SELECT COUNT(*) FROM notification WHERE user_id=? AND is_read=0",
                            (user["id"],)).fetchone()[0]
        pending = 0
        if user["role"] == "ADMIN":
            pending = db.execute(
                "SELECT COUNT(*) FROM application WHERE status IN ('SUBMITTED','REVIEWING')").fetchone()[0]
        return {"unread_count": unread, "pending_count": pending}

    def handle_error(err):
        code = getattr(err, "code", 500) or 500
        desc = getattr(err, "description", None) if code == 400 else None
        return render_template("error.html", code=code,
                               message=desc or ERROR_MESSAGES.get(code, ERROR_MESSAGES[500])), code

    for code in ERROR_MESSAGES:
        app.register_error_handler(code, handle_error)

    if not app.testing:
        handler = RotatingFileHandler(Path(app.config["INSTANCE_DIR"]) / "app.log",
                                      maxBytes=1_000_000, backupCount=5, encoding="utf-8")
        handler.setLevel(logging.WARNING)
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        app.logger.addHandler(handler)

    return app
