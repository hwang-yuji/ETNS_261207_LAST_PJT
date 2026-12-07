"""Vercel 서버리스 진입점: 경조사·복지포인트 관리 시스템(welfare) Flask 앱."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from welfare import create_app  # noqa: E402

app = create_app()
