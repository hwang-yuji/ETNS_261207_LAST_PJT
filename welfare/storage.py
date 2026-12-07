"""증빙 파일 저장소.

- 기본(내 PC·테스트): config.UPLOAD_DIR 폴더
- SUPABASE_URL·SUPABASE_SECRET_KEY가 있으면: Supabase Storage 비공개 버킷 (config.STORAGE_BUCKET)

경로(rel_path)는 '<연도>/<신청번호>/<UUID>.<확장자>' 형식이며 DB attachment.stored_path에 저장됩니다.
"""
import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from flask import current_app


def _use_supabase():
    cfg = current_app.config
    return bool(cfg.get("SUPABASE_URL") and cfg.get("SUPABASE_SECRET_KEY"))


# ---------------------------------------------------------------- 로컬 폴더
def _local_path(rel_path):
    root = Path(current_app.config["UPLOAD_DIR"]).resolve()
    path = (root / rel_path).resolve()
    if root not in path.parents:
        raise FileNotFoundError(rel_path)
    return path


# ---------------------------------------------------------------- Supabase Storage
def _request(method, path, data=None, content_type=None):
    cfg = current_app.config
    key = cfg["SUPABASE_SECRET_KEY"]
    headers = {"apikey": key, "Authorization": f"Bearer {key}"}
    if content_type:
        headers["Content-Type"] = content_type
    req = urllib.request.Request(f"{cfg['SUPABASE_URL'].rstrip('/')}/storage/v1/{path}",
                                 data=data, method=method, headers=headers)
    return urllib.request.urlopen(req, timeout=30)


def _object_path(rel_path):
    bucket = current_app.config["STORAGE_BUCKET"]
    return f"object/{bucket}/{urllib.parse.quote(rel_path)}"


# ---------------------------------------------------------------- 공개 함수
def save(rel_path, data, mime_type):
    if not _use_supabase():
        path = _local_path(rel_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return
    with _request("POST", _object_path(rel_path), data, mime_type):
        pass


def read(rel_path):
    """파일 내용을 bytes로 돌려준다. 없으면 FileNotFoundError."""
    if not _use_supabase():
        path = _local_path(rel_path)
        if not path.exists():
            raise FileNotFoundError(rel_path)
        return path.read_bytes()
    try:
        with _request("GET", _object_path(rel_path)) as res:
            return res.read()
    except urllib.error.HTTPError as e:
        if e.code in (400, 404):
            raise FileNotFoundError(rel_path) from e
        raise


def delete(rel_path):
    if not _use_supabase():
        try:
            _local_path(rel_path).unlink(missing_ok=True)
        except FileNotFoundError:
            pass
        return
    bucket = current_app.config["STORAGE_BUCKET"]
    body = json.dumps({"prefixes": [rel_path]}).encode("utf-8")
    try:
        with _request("DELETE", f"object/{bucket}", body, "application/json"):
            pass
    except urllib.error.URLError as e:
        current_app.logger.warning("증빙 파일 삭제 실패 %s: %s", rel_path, e)
