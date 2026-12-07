from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


class Config:
    INSTANCE_DIR = BASE_DIR / "instance"
    DATABASE = BASE_DIR / "instance" / "welfare.db"
    UPLOAD_DIR = BASE_DIR / "uploads"
    BACKUP_DIR = BASE_DIR / "backups"

    # 업로드 제한
    MAX_FILE_SIZE = 10 * 1024 * 1024          # 파일당 10MB
    MAX_FILES_PER_APP = 5                      # 신청 1건당 5개
    MAX_CONTENT_LENGTH = 55 * 1024 * 1024      # 요청 전체 상한

    # 세션
    PERMANENT_SESSION_LIFETIME = timedelta(minutes=30)
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_NAME = "welfare_session"

    # 계정 보안
    INITIAL_PASSWORD = "12345"
    LOGIN_MAX_FAIL = 5
    LOCK_MINUTES = 15

    # 신청
    EVENT_DEADLINE_DAYS = 90
    DEFAULT_EVENT_ANNUAL_LIMIT = 1_000_000     # 직원 1인당 연간 경조사 총 지원가능 금액(관리자가 변경)
    PER_PAGE = 20
