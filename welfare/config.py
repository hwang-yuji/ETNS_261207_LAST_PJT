import os
from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
ON_VERCEL = bool(os.environ.get("VERCEL"))


class Config:
    INSTANCE_DIR = BASE_DIR / "instance"
    DATABASE = BASE_DIR / "instance" / "welfare.db"
    UPLOAD_DIR = BASE_DIR / "uploads"
    BACKUP_DIR = BASE_DIR / "backups"

    # Supabase — 값이 없으면 내 PC용 SQLite 파일과 uploads/ 폴더를 씁니다.
    DATABASE_URL = os.environ.get("DATABASE_URL")              # PostgreSQL 연결 문자열
    SUPABASE_URL = os.environ.get("SUPABASE_URL")              # 증빙 파일 Storage
    SUPABASE_SECRET_KEY = os.environ.get("SUPABASE_SECRET_KEY")
    STORAGE_BUCKET = os.environ.get("WELFARE_STORAGE_BUCKET", "welfare-evidence")
    # 공개 서버에서 관리자 계정을 처음 만들 때 쓸 초기 비밀번호 (없으면 INITIAL_PASSWORD)
    INITIAL_ADMIN_PASSWORD = (os.environ.get("WELFARE_INITIAL_ADMIN_PASSWORD")
                              or os.environ.get("WELFARE_ADMIN_INITIAL_PASSWORD"))

    # 연동 (형식이 정해지면 welfare/ocr.py, welfare/family.py에 Provider를 추가하고 이름을 넣는다)
    OCR_PROVIDER = os.environ.get("WELFARE_OCR_PROVIDER")      # 증빙 주민번호 자동 판독
    HR_PROVIDER = os.environ.get("WELFARE_HR_PROVIDER")        # 인사 시스템 가족관계

    # 업로드 제한
    MAX_FILE_SIZE = 10 * 1024 * 1024          # 파일당 10MB
    MAX_FILES_PER_APP = 5                      # 신청 1건당 5개
    MAX_CONTENT_LENGTH = 55 * 1024 * 1024      # 요청 전체 상한

    # 세션
    PERMANENT_SESSION_LIFETIME = timedelta(minutes=30)
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_NAME = "welfare_session"
    SESSION_COOKIE_SECURE = ON_VERCEL          # Vercel은 HTTPS로만 서비스

    # 계정 보안
    INITIAL_PASSWORD = "12345"
    LOGIN_MAX_FAIL = 5
    LOCK_MINUTES = 15

    # 신청
    EVENT_DEADLINE_DAYS = 90
    DEFAULT_EVENT_ANNUAL_LIMIT = 1_000_000     # 직원 1인당 연간 경조사 총 지원가능 금액(관리자가 변경)
    PER_PAGE = 20
