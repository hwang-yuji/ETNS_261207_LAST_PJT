"""규정 점검: 지원 대상 여부와 중복 지원 판정.

check()가 돌려주는 항목 하나 = {"key", "label", "state", "detail", "article"}
  state: ok(통과) / block(규정상 불가 — 제출·승인 불가) / warn(담당자 확인 필요)

판정 기준
- 지원 대상 관계: 고른 대상자의 관계가 규정표 항목의 관계 목록에 있어야 한다.
    예) 조의 항목이 '숙부·고모(친가)'만 지원하는데 '배우자 숙부·고모·이모'를 고르면 block.
- 근속 조건: 입사일부터 경조사 발생일까지 최소 근속 개월을 채워야 한다.
- 혼인 상대: 본인 결혼은 등록된 배우자 중 혼인 상대를 골라야 한다.
- 중복 지원: 같은 대상자 × 같은 경조 구분으로 지급됐거나 심사 중인 건을 찾는다.
    본인 결혼은 혼인 상대가 같으면 block(동일인과 중복), 다르면 warn(재혼 확인).
    최대 횟수가 정해진 항목은 그 횟수를 채우면 block, 정해지지 않았으면 warn.
- 다른 직원 신청(관리자만): 이름·생년월일이 같은 대상자로 다른 직원이 같은 경조를 신청했는지.
"""
from datetime import date

from . import regulations as R

COUNTED = ("APPROVED", "SUBMITTED", "REVIEWING", "SUPPLEMENT")    # 지급됐거나 심사 중
IN_PROGRESS = ("SUBMITTED", "REVIEWING", "SUPPLEMENT")              # 아직 처리 중 (같은 내용 재신청 막음)
_STATUS = {"APPROVED": "지급", "SUBMITTED": "심사 중", "REVIEWING": "심사 중", "SUPPLEMENT": "보완 중"}


def is_marriage(rule):
    return any(w in (rule["category"] or "") for w in ("결혼", "혼인"))


def needs_partner(rule, relation):
    return relation == "SELF" and is_marriage(rule)


def months_between(start, end):
    months = (end.year - start.year) * 12 + (end.month - start.month)
    return months - (1 if end.day < start.day else 0)


def _parse(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _prior(db, user_id, rule, exclude_app_id, **match):
    """같은 직원 · 같은 경조 구분 · 지급/심사 중 신청 (회사 규정표 기준)."""
    sql = f"""SELECT a.id, a.status, a.event_date, a.partner_id, a.beneficiary_id
              FROM application a JOIN event_policy p ON p.id = a.policy_id
              WHERE a.user_id=? AND p.category=? AND a.id != ?
                AND a.status IN ({','.join('?' * len(COUNTED))})"""
    params = [user_id, rule["category"], exclude_app_id or 0, *COUNTED]
    for col, value in match.items():
        sql += f" AND a.{col}=?"
        params.append(value)
    return db.execute(sql + " ORDER BY a.id", params).fetchall()


def _pending_msg(who, rule, rows):
    return (f"{who} '{rule['category']}' 신청이 이미 접수되어 처리 중입니다: {_refs(rows)}. "
            "같은 내용으로 다시 신청할 수 없습니다. 결과를 기다리시거나, 고칠 내용이 있으면 그 신청을 열어 수정·취소해 주세요.")


def _refs(rows):
    return ", ".join(f"신청번호 {r['id']}({_STATUS[r['status']]})" for r in rows)


def check(db, user, rule, relation, beneficiary_id=None, partner_id=None, event_date=None,
          exclude_app_id=0, for_admin=False):
    out = []
    article = rule["article_ref"] or ""

    def add(key, label, state, detail):
        out.append(dict(key=key, label=label, state=state, detail=detail,
                        article=article if state == "block" else ""))

    ev = event_date if isinstance(event_date, date) else _parse(event_date)
    codes = R.split_codes(rule["relations"])
    allowed = R.relations_label(rule["relations"])

    # 1) 지원 대상 관계
    if not relation:
        add("eligibility", "지원 대상 관계", "warn", "경조 대상자 정보가 없습니다 (대상자 선택 기능 이전 신청).")
    elif not codes:
        add("eligibility", "지원 대상 관계", "warn",
            f"규정표 '{rule['category']}' 항목에 지원 대상 관계가 지정되지 않았습니다. 규정 원문으로 확인하세요.")
    elif relation not in codes:
        add("eligibility", "지원 대상 관계", "block",
            f"'{R.LABELS.get(relation, relation)}'은(는) 규정상 '{rule['category']}' 지원 대상이 아닙니다. "
            f"지원 대상: {allowed}")
    else:
        add("eligibility", "지원 대상 관계", "ok", f"'{R.LABELS[relation]}'은(는) 지원 대상입니다 ({allowed}).")

    # 2) 근속 조건
    need = rule["min_tenure_months"]
    if need:
        hired = _parse(user["hire_date"])
        if hired is None:
            add("tenure", "근속 조건", "warn", f"입사일이 등록되지 않아 근속 {need}개월 조건을 확인할 수 없습니다.")
        else:
            have = months_between(hired, ev or date.today())
            if have < need:
                add("tenure", "근속 조건", "block", f"근속 {need}개월 이상만 지원합니다. 발생일 기준 근속 {max(have, 0)}개월입니다.")
            else:
                add("tenure", "근속 조건", "ok", f"근속 {have}개월 (조건 {need}개월 이상)")

    # 3) 중복 지원
    if relation and needs_partner(rule, relation):
        if not partner_id:
            add("partner", "혼인 상대", "block",
                "본인 결혼은 혼인 상대(배우자)를 골라야 합니다. 배우자가 목록에 없으면 인사 담당자에게 등록을 요청하세요.")
        else:
            same = _prior(db, user["id"], rule, exclude_app_id, partner_id=partner_id)
            other = [r for r in _prior(db, user["id"], rule, exclude_app_id) if r["partner_id"] != partner_id]
            pending = [r for r in same if r["status"] in IN_PROGRESS]
            if pending:
                add("duplicate", "중복 지원", "block", _pending_msg("같은 배우자와의 결혼", rule, pending))
            elif same:
                add("duplicate", "중복 지원", "block",
                    f"같은 배우자와의 결혼으로 이미 신청·지원받은 내역이 있습니다: {_refs(same)}")
            elif other:
                add("duplicate", "중복 지원", "warn",
                    f"다른 배우자와의 결혼 지원 이력이 있습니다: {_refs(other)}. 재혼인지 담당자가 확인합니다.")
            else:
                add("duplicate", "중복 지원", "ok", "같은 배우자와의 결혼으로 지원받은 이력이 없습니다.")
    elif relation:
        match = {"beneficiary_id": beneficiary_id} if beneficiary_id else {"beneficiary_relation": "SELF"}
        prior = _prior(db, user["id"], rule, exclude_app_id, **match)
        limit = rule["max_count"]
        same_day = [r for r in prior if ev and r["event_date"] == ev.isoformat()]
        who = "같은 대상자" if beneficiary_id else "본인"
        pending = [r for r in prior if r["status"] in IN_PROGRESS]
        if pending:
            add("duplicate", "중복 지원", "block", _pending_msg(f"{who}에 대한", rule, pending))
        elif limit and len(prior) >= limit:
            add("duplicate", "중복 지원", "block",
                f"{who} 기준 '{rule['category']}' 지원은 {limit}회까지입니다. 이미 {len(prior)}건: {_refs(prior)}")
        elif same_day:
            add("duplicate", "중복 지원", "block", f"{who}의 같은 날짜 '{rule['category']}' 신청이 있습니다: {_refs(same_day)}")
        elif prior:
            add("duplicate", "중복 지원", "warn",
                f"{who}에 대한 '{rule['category']}' 이력이 있습니다: {_refs(prior)}. 다른 경조사인지 담당자가 확인합니다.")
        else:
            add("duplicate", "중복 지원", "ok", f"{who}에 대한 '{rule['category']}' 지원 이력이 없습니다.")

    # 4) 다른 직원이 같은 대상자로 신청 (관리자 화면에서만 — 다른 직원 정보는 직원에게 보이지 않는다)
    if for_admin:
        target_id = partner_id if relation and needs_partner(rule, relation) else beneficiary_id
        if target_id:
            others = _same_person_elsewhere(db, user["id"], target_id, rule)
            if others:
                add("cross", "다른 직원 신청", "warn",
                    "이름·생년월일이 같은 대상자로 다른 직원의 같은 경조 신청이 있습니다: "
                    + ", ".join(f"{r['emp_no']} 신청번호 {r['id']}({_STATUS[r['status']]})" for r in others)
                    + ". 사내 부부·형제 등 각자 지원 대상인지 확인하세요.")
    return out


def _same_person_elsewhere(db, user_id, member_id, rule):
    m = db.execute("SELECT * FROM family_member WHERE id=?", (member_id,)).fetchone()
    if m is None or not m["birth_date"]:
        return []
    return db.execute(
        f"""SELECT a.id, a.status, u.emp_no FROM application a
            JOIN event_policy p ON p.id = a.policy_id
            JOIN family_member fm ON fm.id = COALESCE(a.partner_id, a.beneficiary_id)
            JOIN user u ON u.id = a.user_id
            WHERE fm.company_id=? AND fm.name=? AND fm.birth_date=? AND a.user_id != ?
              AND p.category=? AND a.status IN ({','.join('?' * len(COUNTED))})
            ORDER BY a.id""",
        (m["company_id"], m["name"], m["birth_date"], user_id, rule["category"], *COUNTED)).fetchall()


def blocked(results):
    return [r for r in results if r["state"] == "block"]
