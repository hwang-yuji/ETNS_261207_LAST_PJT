"""가족관계 등록부 (경조 대상자).

신청할 때 대상자를 이름으로 적지 않고 '등록된 가족'에서 고르게 한다. 그래야
- 동명이인과 헷갈리지 않고 (가족 1명 = 번호 1개)
- 같은 대상자에 대한 과거 지급 내역을 정확히 찾을 수 있다 (중복 판정은 다음 단계).

가족 정보는 인사 시스템이 원본이다. 들여오는 방법:
1) CSV 일괄 등록 (지금 사용) — 인사 시스템에서 내려받은 파일을 관리자가 올린다.
2) 인사 시스템 연동 (HR_PROVIDER) — 이트너스 인사 시스템 형식이 정해지면 Provider를 추가한다.
   보안 원칙: 사내망(또는 VPN·전용선)에서 우리 서버가 '가져오는(pull)' 방식, 필요한 열(사번·관계·이름·생년월일·
   인사번호)만, 인증서·토큰은 환경변수로. 주민등록번호는 받지 않는다.
"""
from datetime import date

from flask import current_app

from . import regulations as R

CSV_HEADER = ["사번", "관계", "이름", "생년월일", "인사번호"]
SOURCE_LABELS = {"CSV": "CSV", "MANUAL": "직접 입력", "HR": "인사 시스템"}
FAMILY_RELATIONS = [(c, label) for c, label, _ in R.RELATIONS if c != "SELF"]   # 본인은 등록하지 않는다


def parse_relation(text):
    """'배우자' / 'SPOUSE' / '배우자 부모' → 관계 코드 1개. 못 알아보면 None."""
    text = (text or "").strip()
    if text.upper() in R.LABELS:
        code = text.upper()
    else:
        label_map = {label.replace(" ", ""): c for c, label, _ in R.RELATIONS}
        code = label_map.get(text.replace(" ", ""))
        if code is None:
            codes = R.parse_target(text)
            code = codes[0] if len(codes) == 1 else None
    return code if code and code != "SELF" else None


def birth_year_label(birth_date):
    """목록 화면에는 생년월일 대신 'YYYY년생'만 보여준다."""
    return f"{birth_date[:4]}년생" if birth_date else ""


def member_label(relation, name, birth_date):
    parts = [R.LABELS.get(relation, relation or ""), name or ""]
    text = " · ".join(p for p in parts if p)
    year = birth_year_label(birth_date)
    return f"{text} ({year})" if year else text


def beneficiary_label(row):
    """신청 행(APP_SELECT)의 경조 대상자 표시."""
    rel = row["beneficiary_relation"]
    if not rel:
        return "-"
    if rel == "SELF":
        return "본인"
    return member_label(rel, row["beneficiary_name"], row["beneficiary_birth"])


def members_of(db, user_id, active_only=True):
    sql = "SELECT * FROM family_member WHERE user_id=?"
    if active_only:
        sql += " AND is_active=1"
    rows = db.execute(sql + " ORDER BY id", (user_id,)).fetchall()
    order = {c: i for i, c in enumerate(R.CODES)}
    return sorted(rows, key=lambda r: (order.get(r["relation"], 99), r["id"]))


def upsert(db, company_id, rows, source, deactivate_missing=False):
    """가족 목록을 등록·갱신한다.

    rows: [{"line", "emp_no", "relation", "name", "birth_date", "hr_ref"}] (관계는 글자 또는 코드)
    같은 사람 찾기: 인사번호가 있으면 (회사, 인사번호), 없으면 (직원, 관계, 이름, 생년월일).
    deactivate_missing: 파일에 나온 직원의 가족 중 이번 파일에 없는 사람은 '해제'(삭제하지 않음).
    돌려주는 값: (추가 수, 갱신 수, 해제 수, 오류 목록)
    """
    created = updated = 0
    errors, seen_ids, seen_users = [], set(), set()
    for row in rows:
        line = row.get("line", "-")
        emp_no = (row.get("emp_no") or "").strip()
        user = db.execute("SELECT id FROM user WHERE emp_no=? AND company_id=?", (emp_no, company_id)).fetchone()
        relation = parse_relation(row.get("relation"))
        name = (row.get("name") or "").strip()[:50]
        birth = (row.get("birth_date") or "").strip() or None
        hr_ref = (row.get("hr_ref") or "").strip()[:50] or None
        err = None
        if user is None:
            err = "이 회사에 없는 사번"
        elif relation is None:
            err = "관계를 알 수 없음(예: 배우자, 부모, 배우자 부모, 숙부·고모(친가))"
        elif not name:
            err = "이름 없음"
        elif birth and _parse_date(birth) is None:
            err = "생년월일 형식 오류(YYYY-MM-DD)"
        if err:
            errors.append(f"{line}행({emp_no or '-'}): {err}")
            continue
        found = None
        if hr_ref:
            found = db.execute("SELECT id FROM family_member WHERE company_id=? AND hr_ref=?",
                               (company_id, hr_ref)).fetchone()
        if found is None:
            found = db.execute(
                """SELECT id FROM family_member WHERE user_id=? AND relation=? AND name=?
                   AND COALESCE(birth_date,'')=?""", (user["id"], relation, name, birth or "")).fetchone()
        if found:
            db.execute("""UPDATE family_member SET user_id=?, relation=?, name=?, birth_date=?,
                                 hr_ref=COALESCE(?, hr_ref), source=?, is_active=1,
                                 updated_at=datetime('now','localtime') WHERE id=?""",
                       (user["id"], relation, name, birth, hr_ref, source, found["id"]))
            seen_ids.add(found["id"])
            updated += 1
        else:
            new_id = db.execute(
                """INSERT INTO family_member (company_id, user_id, relation, name, birth_date, hr_ref, source)
                   VALUES (?,?,?,?,?,?,?)""",
                (company_id, user["id"], relation, name, birth, hr_ref, source)).lastrowid
            seen_ids.add(new_id)
            created += 1
        seen_users.add(user["id"])
    removed = 0
    if deactivate_missing:
        for uid in seen_users:
            for m in db.execute("SELECT id FROM family_member WHERE user_id=? AND is_active=1", (uid,)).fetchall():
                if m["id"] not in seen_ids:
                    db.execute("UPDATE family_member SET is_active=0, updated_at=datetime('now','localtime') "
                               "WHERE id=?", (m["id"],))
                    removed += 1
    return created, updated, removed, errors


def _parse_date(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- 인사 시스템 연동
class HRNotConfigured(Exception):
    pass


def hr_provider_name():
    return current_app.config.get("HR_PROVIDER") or ""


def sync_from_hr(db, company_id):
    """설정된 인사 시스템에서 가족 목록을 가져와 반영한다.

    Provider는 fetch_family(company_code) -> [{"emp_no","relation","name","birth_date","hr_ref"}] 하나만
    구현하면 된다. 아직 이트너스 인사 시스템 형식이 정해지지 않아 등록된 Provider가 없다.
    """
    provider = _PROVIDERS.get(hr_provider_name())
    if provider is None:
        raise HRNotConfigured("인사 시스템 연동이 설정되지 않았습니다. CSV 일괄 등록을 사용하세요.")
    rows = [dict(r, line=i) for i, r in enumerate(provider(company_id), start=1)]
    return upsert(db, company_id, rows, "HR", deactivate_missing=True)


_PROVIDERS = {}     # 예: {"etners-hr": etners_hr.fetch_family}
