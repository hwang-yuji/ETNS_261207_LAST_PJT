"""할 일 웹앱 (Flask + Supabase)

할 일 데이터는 Supabase(PostgreSQL)의 todos 테이블에 저장합니다.
브라우저는 이 서버의 /api/todos 만 호출하고, Supabase secret 키는
서버 환경변수(SUPABASE_URL, SUPABASE_SECRET_KEY)에만 둡니다.
"""

import json
import os
import urllib.error
import urllib.request
from pathlib import Path

from flask import Flask, jsonify, render_template, request


def load_local_env():
    """내 PC에서 실행할 때 .env.supabase 파일의 값을 환경변수로 읽습니다."""
    env_file = Path(__file__).with_name(".env.supabase")
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


load_local_env()

app = Flask(__name__)

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_SECRET_KEY = os.environ.get("SUPABASE_SECRET_KEY", "")
MAX_TEXT = 200


class SupabaseError(Exception):
    pass


def supabase(method, query="", body=None):
    """Supabase REST(PostgREST)로 todos 테이블을 호출합니다."""
    if not SUPABASE_URL or not SUPABASE_SECRET_KEY:
        raise SupabaseError("Supabase 환경변수가 설정되지 않았습니다.")
    req = urllib.request.Request(
        f"{SUPABASE_URL}/rest/v1/todos{query}",
        method=method,
        data=json.dumps(body).encode("utf-8") if body is not None else None,
        headers={
            "apikey": SUPABASE_SECRET_KEY,
            "Authorization": f"Bearer {SUPABASE_SECRET_KEY}",
            "Content-Type": "application/json",
            "Prefer": "return=representation",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as res:
            raw = res.read()
            return json.loads(raw) if raw else []
    except (urllib.error.URLError, TimeoutError) as e:
        app.logger.error("Supabase 요청 실패: %s", e)
        raise SupabaseError("데이터베이스 요청에 실패했습니다.") from e


@app.errorhandler(SupabaseError)
def handle_supabase_error(e):
    return jsonify(error=str(e)), 502


@app.route("/")
def index():
    return render_template("index.html")


@app.get("/api/todos")
def list_todos():
    return jsonify(supabase("GET", "?select=id,text,done&order=created_at.desc"))


@app.post("/api/todos")
def create_todo():
    text = str((request.get_json(silent=True) or {}).get("text", "")).strip()
    if not text or len(text) > MAX_TEXT:
        return jsonify(error=f"할 일은 1~{MAX_TEXT}자로 입력하세요."), 400
    rows = supabase("POST", "?select=id,text,done", {"text": text})
    return jsonify(rows[0]), 201


@app.patch("/api/todos/<int:todo_id>")
def update_todo(todo_id):
    done = (request.get_json(silent=True) or {}).get("done")
    if not isinstance(done, bool):
        return jsonify(error="done 값이 필요합니다."), 400
    rows = supabase("PATCH", f"?id=eq.{todo_id}&select=id,text,done", {"done": done})
    if not rows:
        return jsonify(error="할 일을 찾을 수 없습니다."), 404
    return jsonify(rows[0])


@app.delete("/api/todos/<int:todo_id>")
def delete_todo(todo_id):
    supabase("DELETE", f"?id=eq.{todo_id}")
    return "", 204


if __name__ == "__main__":
    # 5000번은 루트 폴더의 기존 할 일 앱이 쓰므로 5001번을 사용합니다.
    app.run(debug=True, port=5001)
