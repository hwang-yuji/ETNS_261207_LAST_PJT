"""DB와 증빙 파일을 백업한다.  실행: .\\.venv\\Scripts\\python.exe -m welfare.backup

Windows 작업 스케줄러에 매일 1회 등록해 쓰면 된다. 30일 넘은 백업은 지운다.
"""
import shutil
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from .config import Config

KEEP_DAYS = 30


def run():
    root = Path(Config.BACKUP_DIR)
    target = root / datetime.now().strftime("%Y%m%d_%H%M%S")
    target.mkdir(parents=True, exist_ok=True)

    src_db = Path(Config.DATABASE)
    if src_db.exists():
        src = sqlite3.connect(src_db)
        dst = sqlite3.connect(target / "welfare.db")
        with dst:
            src.backup(dst)          # 사용 중에도 일관된 사본을 만든다
        src.close()
        dst.close()
    uploads = Path(Config.UPLOAD_DIR)
    if uploads.exists():
        shutil.copytree(uploads, target / "uploads")

    cutoff = datetime.now() - timedelta(days=KEEP_DAYS)
    for old in root.iterdir():
        try:
            if old.is_dir() and datetime.strptime(old.name, "%Y%m%d_%H%M%S") < cutoff:
                shutil.rmtree(old)
        except ValueError:
            continue
    print(f"백업 완료: {target}")


if __name__ == "__main__":
    run()
