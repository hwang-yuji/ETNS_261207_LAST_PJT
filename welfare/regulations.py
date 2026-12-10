"""회사별 복리후생 규정: 복리후생 종류, 관계 코드, 규정표 항목 해석, 규정 문서.

규정표(event_policy) 한 줄 = 복리후생 종류(경조사·학자금·의료비 …) × 지원 항목 × 지원 대상 관계(여러 개)
× 금액(정액 또는 실비 한도)·조건.
관계는 자유 문자열 대신 아래 코드로 저장한다. 그래야 "숙부까지만 지원하는데 배우자 숙부를 신청" 같은
대상 여부를 시스템이 판정할 수 있다. (판정 자체는 다음 단계: 가족관계 등록 후)
"""
import re
import uuid

from . import storage

# (코드, 화면 이름, 묶음) — 묶음은 선택 화면에서 보기 좋게 나누는 용도
RELATIONS = [
    ("SELF", "본인", "본인·배우자"),
    ("SPOUSE", "배우자", "본인·배우자"),
    ("CHILD", "자녀", "직계"),
    ("GRANDCHILD", "손자녀", "직계"),
    ("PARENT", "부모", "직계"),
    ("GRANDPARENT", "조부모(친가)", "직계"),
    ("MATERNAL_GRANDPARENT", "외조부모", "직계"),
    ("SIBLING", "형제자매", "방계"),
    ("UNCLE_AUNT", "숙부·고모(친가)", "방계"),
    ("MATERNAL_UNCLE_AUNT", "외숙부·이모(외가)", "방계"),
    ("SPOUSE_PARENT", "배우자 부모", "배우자 가족"),
    ("SPOUSE_GRANDPARENT", "배우자 조부모", "배우자 가족"),
    ("SPOUSE_SIBLING", "배우자 형제자매", "배우자 가족"),
    ("SPOUSE_UNCLE_AUNT", "배우자 숙부·고모·이모", "배우자 가족"),
]
LABELS = {code: label for code, label, _ in RELATIONS}

# 복리후생 종류 (화면에 보이는 순서) — 이름, 한 줄 설명
BENEFIT_TYPES = [
    ("경조사", "결혼·출산·조의·회갑 등 경조금"),
    ("학자금", "본인·자녀 등록금과 학비"),
    ("의료비", "입원·수술 등 의료비 실비"),
    ("자기계발", "교육·자격증·도서 비용"),
    ("건강검진", "종합건강검진 지원"),
    ("주거·생활", "주거·이사·생활 안정 지원"),
    ("휴양·여가", "휴양시설·여가 활동 지원"),
    ("기타", "회사가 정한 그 밖의 복리후생"),
]
BENEFIT_NAMES = [name for name, _ in BENEFIT_TYPES]
BENEFIT_DESC = dict(BENEFIT_TYPES)
AMOUNT_MODES = {"FIXED": "정액", "ACTUAL": "실비(한도 안에서 실제 금액)"}
CODES = [code for code, _, _ in RELATIONS]

# 예전 '대상' 문자열 → 관계 코드 (기존 기준표를 옮길 때 사용)
_WORDS = {
    "본인": ["SELF"], "배우자": ["SPOUSE"], "자녀": ["CHILD"], "자녀들": ["CHILD"],
    "손자녀": ["GRANDCHILD"], "부모": ["PARENT"], "양친": ["PARENT"],
    "조부모": ["GRANDPARENT"], "친조부모": ["GRANDPARENT"], "외조부모": ["MATERNAL_GRANDPARENT"],
    "형제자매": ["SIBLING"], "형제": ["SIBLING"],
    "숙부": ["UNCLE_AUNT"], "고모": ["UNCLE_AUNT"], "백숙부": ["UNCLE_AUNT"],
    "외숙부": ["MATERNAL_UNCLE_AUNT"], "이모": ["MATERNAL_UNCLE_AUNT"],
    "배우자부모": ["SPOUSE_PARENT"], "장인장모": ["SPOUSE_PARENT"], "시부모": ["SPOUSE_PARENT"],
    "배우자조부모": ["SPOUSE_GRANDPARENT"], "배우자형제자매": ["SPOUSE_SIBLING"],
    "배우자숙부": ["SPOUSE_UNCLE_AUNT"],
}


def parse_target(text):
    """'부모·배우자' 같은 예전 대상 문자열을 관계 코드 목록으로. 모르는 말은 건너뛴다."""
    codes = []
    for word in re.split(r"[·,/、]+|및", text or ""):
        word = re.sub(r"[\s()]", "", word)
        for code in _WORDS.get(word, []):
            if code not in codes:
                codes.append(code)
    return codes


def split_codes(value):
    """DB에 저장된 'SELF,SPOUSE' → ['SELF', 'SPOUSE'] (알 수 없는 코드는 버림)."""
    return [c for c in (value or "").split(",") if c in LABELS]


def join_codes(codes):
    """선택한 코드를 RELATIONS 순서대로 정리해 'SELF,SPOUSE'로."""
    picked = set(codes)
    return ",".join(c for c in CODES if c in picked)


def relations_label(value):
    return "·".join(LABELS[c] for c in split_codes(value))


def grouped():
    """선택 화면용: [(묶음, [(코드, 이름), ...]), ...]"""
    out = []
    for code, label, group in RELATIONS:
        if not out or out[-1][0] != group:
            out.append((group, []))
        out[-1][1].append((code, label))
    return out


def conditions(rule):
    """규정표 한 줄의 지원 조건을 사람이 읽는 문장 목록으로."""
    out = []
    if rule["max_count"]:
        out.append(f"같은 대상자 기준 {rule['max_count']}회까지")
    if rule["min_tenure_months"]:
        out.append(f"근속 {rule['min_tenure_months']}개월 이상")
    return out


def rule_view(rule):
    """템플릿에서 쓰기 좋게 규정표 한 줄을 dict로."""
    d = dict(rule)
    d["relation_codes"] = split_codes(rule["relations"])
    d["relation_label"] = relations_label(rule["relations"]) or rule["target"]
    d["conditions"] = conditions(rule)
    d["benefit_type"] = rule["benefit_type"] or "경조사"
    d["is_actual"] = rule["amount_mode"] == "ACTUAL"
    d["amount_label"] = amount_label(rule)
    return d


def amount_label(rule):
    """'500,000원' 또는 '실비 · 한도 300,000원'"""
    won = f"{int(rule['amount'] or 0):,}원"
    return f"실비 · 한도 {won}" if rule["amount_mode"] == "ACTUAL" else won


def benefit_order(name):
    return BENEFIT_NAMES.index(name) if name in BENEFIT_NAMES else len(BENEFIT_NAMES)


def by_type(rules):
    """[(종류, 설명, [규정 항목, ...]), ...] — 종류 순서대로"""
    groups = {}
    for r in rules:
        groups.setdefault(r["benefit_type"], []).append(r)
    return [(name, BENEFIT_DESC.get(name, ""), groups[name]) for name in sorted(groups, key=benefit_order)]


def active_rules(db, company_id):
    rows = db.execute(
        "SELECT * FROM event_policy WHERE is_active=1 AND company_id=? ORDER BY category, id",
        (company_id,)).fetchall()
    return sorted((rule_view(r) for r in rows), key=lambda r: benefit_order(r["benefit_type"]))


# ---------------------------------------------------------------- 규정 예시
# 헷갈리기 쉬운 관계 짝: 규정표에 앞의 관계는 있는데 뒤의 관계가 없으면 '지원 안 되는 예'로 보여 준다.
LOOKALIKES = [
    ("UNCLE_AUNT", "SPOUSE_UNCLE_AUNT"), ("UNCLE_AUNT", "MATERNAL_UNCLE_AUNT"),
    ("PARENT", "SPOUSE_PARENT"), ("GRANDPARENT", "MATERNAL_GRANDPARENT"),
    ("GRANDPARENT", "SPOUSE_GRANDPARENT"), ("SIBLING", "SPOUSE_SIBLING"),
]


def _won(n):
    return f"{int(n):,}원"


def examples(rules, ok_count=3, no_count=4):
    """규정표로 '이런 경우 지원돼요 / 안 돼요' 예시를 만든다. [{'ok': bool, 'text': str, 'why': str}, ...]
    안 되는 예는 헷갈리기 쉬운 관계 → 근속 조건 → 횟수 제한 순으로 보여 준다."""
    ok, lookalike, tenure, count, seen = [], [], [], [], set()
    by_category = {}
    for r in rules:
        by_category.setdefault(r["category"], set()).update(r["relation_codes"])
    for r in rules:
        codes = r["relation_codes"]
        who = LABELS[codes[0]] if codes else "대상자"
        if r["is_actual"]:
            spent = max(10_000, round(int(r["amount"]) * 0.6, -4))
            ok.append({"ok": True, "text": f"{who} {r['category']} {_won(spent)} 사용",
                       "why": f"영수증 금액 {_won(spent)} 지원 (한도 {_won(r['amount'])} 안)"})
        else:
            ok.append({"ok": True, "text": f"{who} {r['category']}",
                       "why": f"{_won(r['amount'])} 지원"})
        for rank, (have, miss) in enumerate(LOOKALIKES):
            key = (r["category"], miss)
            if have in codes and miss not in by_category[r["category"]] and key not in seen:
                seen.add(key)
                lookalike.append({"ok": False, "rank": rank, "text": f"{LABELS[miss]} {r['category']}",
                           "why": f"지원 대상 아님 (규정은 '{LABELS[have]}'까지)"})
        if r["min_tenure_months"]:
            tenure.append({"ok": False, "text": f"입사 {max(1, int(r['min_tenure_months']) // 2)}개월 차에 {r['category']} 신청",
                       "why": f"근속 {r['min_tenure_months']}개월 이상만 지원"})
        if r["max_count"] and not count:
            count.append({"ok": False, "text": f"같은 대상자로 {r['category']} {int(r['max_count']) + 1}번째 신청",
                       "why": f"같은 대상자 기준 {r['max_count']}회까지 지원"})
    lookalike.sort(key=lambda e: e["rank"])         # 가장 헷갈리는 관계(숙부·고모 ↔ 배우자 숙부 등)부터
    return ok[:ok_count] + (lookalike[:2] + tenure[:1] + count + lookalike[2:])[:no_count]


# ---------------------------------------------------------------- 규정 버전
RULE_CHANGE_ACTIONS = ("POLICY_CREATE", "POLICY_UPDATE", "LIMIT_UPDATE", "REGULATION_UPLOAD")


def version_info(db, company_id, company_name):
    """지금 적용 중인 규정이 언제 것인지: 현재 규정 원문(판·시행일·등록일), 규정표 최종 수정일, 예전 판 이력."""
    marks = ",".join("?" for _ in RULE_CHANGE_ACTIONS)
    row = db.execute(
        f"SELECT MAX(created_at) AS at FROM audit_log WHERE action IN ({marks}) AND target LIKE ?",
        (*RULE_CHANGE_ACTIONS, f"{company_name}/%")).fetchone()
    history = db.execute(
        "SELECT title, version, effective_date, uploaded_at FROM regulation_doc WHERE company_id=? "
        "AND is_current=0 ORDER BY id DESC LIMIT 5", (company_id,)).fetchall()
    return {
        "doc": current_doc(db, company_id),
        "rules_updated_at": str(row["at"])[:10] if row and row["at"] else None,
        "history": history,
    }


# ---------------------------------------------------------------- 규정 문서 (원문 PDF)
def current_doc(db, company_id):
    return db.execute(
        "SELECT * FROM regulation_doc WHERE company_id=? AND is_current=1 ORDER BY id DESC LIMIT 1",
        (company_id,)).fetchone()


def save_doc(db, company_id, item, title, version, effective_date, uploaded_by):
    """규정 원문을 저장하고 그 회사의 '현재 규정'으로 바꾼다. 예전 판은 이력으로 남긴다."""
    rel_path = f"regulations/{company_id}/{uuid.uuid4().hex}.pdf"
    storage.save(rel_path, item["data"], "application/pdf")
    db.execute("UPDATE regulation_doc SET is_current=0 WHERE company_id=?", (company_id,))
    return db.execute(
        """INSERT INTO regulation_doc (company_id, title, version, effective_date, original_name,
                                       stored_path, size_bytes, uploaded_by, is_current)
           VALUES (?,?,?,?,?,?,?,?,1)""",
        (company_id, title, version, effective_date, item["name"], rel_path, len(item["data"]),
         uploaded_by)).lastrowid
