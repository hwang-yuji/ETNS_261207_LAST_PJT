"""화면 아래 '자주 묻는 질문' 도우미.

두 가지 방식으로 답한다.
  1. 키워드 FAQ (기본): 아래 FAQ 목록에서 질문과 가장 비슷한 답을 찾는다. 외부로 아무것도 보내지 않는다.
  2. AI 답변 (선택): 환경변수 ANTHROPIC_API_KEY가 있고 anthropic 패키지가 설치돼 있으면
     Claude가 FAQ와 '그 회사의 복리후생 규정표'만 근거로 답한다.

AI에 보내는 것: 질문 글(주민번호·전화번호를 가린 뒤), FAQ, 회사 규정표.
AI에 보내지 않는 것: 이름·사번·신청 내역·가족·증빙서류 등 개인 정보.
질문과 답은 저장하지 않는다. 비용을 막으려고 한 사람이 1시간에 쓸 수 있는 횟수를 제한한다.
"""
import logging
import os
import re
import time

from flask import Blueprint, current_app, g, jsonify, request, session

from . import guide as G
from .db import get_db
from .regulations import active_rules

bp = Blueprint("faq", __name__)
log = logging.getLogger(__name__)

MODEL = "claude-opus-5-5"
MAX_QUESTION = 300
AI_PER_HOUR = 20

# 이 시스템 자체에 대한 질문 (반송 사유 FAQ와 개인정보 Q&A에 더해)
SYSTEM_QA = [
    ("우리 회사 복리후생 규정은 어디서 보나요?",
     "위쪽 메뉴의 '회사 규정'에서 지원 구분·대상·금액·조건과 규정 원문(PDF)을 볼 수 있습니다. "
     "신청 화면에서도 고른 종류의 규정이 함께 보입니다."),
    ("가족이 대상자 목록에 없어요. 어떻게 하나요?",
     "대상자(가족)는 인사 시스템에 등록된 가족관계로 정해집니다. 목록에 없거나 틀리면 인사 담당자에게 "
     "가족관계 등록·수정을 요청해 주세요. 동명이인을 구분하려고 이름을 직접 입력할 수는 없습니다."),
    ("배우자의 숙부·조부모도 지원되나요?",
     "회사마다 다릅니다. '회사 규정'의 지원 대상 칸에 적힌 관계만 지원됩니다. 대상이 아닌 관계를 고르면 "
     "신청 화면에서 바로 '지원 대상 아님'으로 표시되고 제출할 수 없습니다."),
    ("재혼도 결혼 축하금을 받을 수 있나요?",
     "같은 배우자로는 한 번만 지원됩니다. 다른 배우자와의 재혼은 회사 규정의 횟수 제한 안에서 지원될 수 "
     "있습니다. 신청할 때 배우자를 꼭 골라 주세요."),
    ("서류를 올렸는데 자동으로 반송됐어요.",
     "올린 서류에서 주민등록번호 뒷자리가 보이면 개인정보 보호를 위해 자동으로 반송되고 원본 파일은 바로 "
     "지워집니다. '내 신청'에서 반송 사유와 가려진 미리보기를 확인하고, 뒷자리를 가린 서류로 다시 올려 주세요."),
    ("올린 증빙서류를 다시 내려받을 수 있나요?",
     "아니요. 증빙서류는 화면에서 보기만 할 수 있고, 검토가 끝나면(승인·반려·취소) 원본이 바로 삭제됩니다."),
]


def faq_items():
    items = [(it["q"], G.fill(it["a"], deadline=current_app.config["EVENT_DEADLINE_DAYS"]), it["title"])
             for it in G.GUIDE]
    items += [(q, a, "") for q, a in G.PRIVACY_QA]
    items += [(q, a, "") for q, a in SYSTEM_QA]
    return items


# ---------------------------------------------------------------- 키워드 FAQ
_WORD = re.compile(r"[0-9A-Za-z가-힣]+")


def _grams(text):
    """한국어는 띄어쓰기·조사가 제각각이라 두 글자씩 끊어 비교한다."""
    out = set()
    for w in _WORD.findall(text or ""):
        out.update(w[i:i + 2] for i in range(max(1, len(w) - 1)))
    return out


def keyword_answers(question, limit=3):
    q = _grams(question)
    if not q:
        return []
    scored = []
    for fq, fa, title in faq_items():
        target = _grams(fq + " " + title)
        score = len(q & target) * 2 + len(q & _grams(fa)) * 0.5
        if score >= 2:
            scored.append((score, fq, fa))
    scored.sort(key=lambda s: -s[0])
    return [{"q": fq, "a": fa} for _, fq, fa in scored[:limit]]


# ---------------------------------------------------------------- 규정표 자동 답변 (AI 없이)
# 질문 속 말 → 관계 코드. 긴 말부터 찾고, 찾은 자리는 지워서 '배우자 숙부'가 '숙부'로 또 잡히지 않게 한다.
_REL_WORDS = {
    "SPOUSE_UNCLE_AUNT": ["배우자숙부", "배우자고모", "배우자이모", "배우자외숙부", "배우자삼촌", "처삼촌", "처숙부",
                          "처이모", "처고모", "시삼촌", "시숙부", "시고모", "시이모"],
    "SPOUSE_GRANDPARENT": ["배우자조부모", "배우자할머니", "배우자할아버지", "처조부모", "시조부모", "처할머니",
                           "처할아버지", "시할머니", "시할아버지"],
    "SPOUSE_SIBLING": ["배우자형제자매", "배우자형제", "배우자자매", "처남", "처형", "처제", "시누이", "시동생",
                       "시아주버니", "동서"],
    "SPOUSE_PARENT": ["배우자부모", "배우자아버지", "배우자어머니", "장인", "장모", "시부모", "시아버지", "시어머니",
                      "처부모"],
    "MATERNAL_GRANDPARENT": ["외조부모", "외할머니", "외할아버지", "외조부", "외조모"],
    "MATERNAL_UNCLE_AUNT": ["외숙부", "외삼촌", "이모", "외숙모"],
    "GRANDPARENT": ["친조부모", "조부모", "할머니", "할아버지", "조부", "조모"],
    "UNCLE_AUNT": ["숙부", "삼촌", "고모", "큰아버지", "작은아버지", "백부", "숙모"],
    "GRANDCHILD": ["손자녀", "손자", "손녀"],
    "SIBLING": ["형제자매", "형제", "자매", "누나", "언니", "오빠", "남동생", "여동생", "동생"],
    "PARENT": ["부모님", "부모", "아버지", "어머니", "아빠", "엄마", "부친", "모친"],
    "CHILD": ["자녀", "아들", "딸", "자식"],
    "SPOUSE": ["배우자", "아내", "남편", "부인", "와이프"],
    "SELF": ["본인", "제가", "내가", "저의", "제결혼", "나의"],
}
# 질문 속 말 → 규정표 항목 이름에 들어 있는 말
_ITEM_WORDS = {
    "조의": ["조의", "조사", "부고", "장례", "돌아가", "별세", "사망", "상을당", "부의"],
    "결혼": ["결혼", "혼인", "결혼식", "예식", "재혼"],
    "출산": ["출산", "출생", "아기", "애기", "태어"],
    "회갑": ["회갑", "환갑", "칠순", "고희", "팔순"],
    "등록금": ["등록금", "학자금", "학비", "대학"],
    "입원": ["의료비", "입원", "수술", "병원비", "치료비"],
    "교육": ["자기계발", "교육", "도서", "자격증", "강의", "수강"],
    "검진": ["건강검진", "검진", "종합검진"],
}


def _find_relation(text):
    pairs = sorted(((w, code) for code, words in _REL_WORDS.items() for w in words), key=lambda p: -len(p[0]))
    for word, code in pairs:
        if word in text:
            return code, word
    return None, None


def _find_items(text, rules):
    text = text.replace("경조사", "")          # '경조사' 안의 '조사'를 조의로 잘못 읽지 않게
    keys = [k for k, words in _ITEM_WORDS.items() if any(w in text for w in words)]
    return [r for r in rules if any(k in (r["category"] or "") or k in (r["benefit_type"] or "") for k in keys)]


def _rule_line(r):
    cond = ", ".join(r["conditions"])
    return (f"{r['benefit_type']} '{r['category']}' — 대상 {r['relation_label']}, {r['amount_label']}"
            + (f", 조건 {cond}" if cond else "") + (f" (근거: {r['article_ref']})" if r["article_ref"] else ""))


def rule_answer(question, company_id):
    """질문에서 대상 관계와 항목을 찾아 이 회사 규정표로 답한다. 찾지 못하면 None.

    AI가 아니라 규정표를 그대로 찾아 읽는 방식이라, 규정표에 있는 내용만 답한다.
    """
    if not company_id:
        return None
    from .regulations import LABELS
    text = re.sub(r"\s+", "", question)
    rules = active_rules(get_db(), company_id)
    code, _ = _find_relation(text)
    items = _find_items(text, rules)
    if not items and not code:
        return None
    if code and code != "SELF" and not items and not any(code in r["relation_codes"] for r in rules):
        return (f"'{LABELS[code]}'은(는) 우리 회사 규정표의 어느 항목에도 지원 대상으로 들어 있지 않습니다. "
                "규정에 없는 경우는 인사 담당자에게 문의해 주세요.")
    if code and items:
        ok = [r for r in items if code in r["relation_codes"]]
        if ok:
            r = ok[0]
            head = f"네, 지원됩니다. '{LABELS[code]}'은(는) {_rule_line(r)}에 해당합니다."
            docs = f" 필수 증빙은 {r['required_docs']}입니다." if r["required_docs"] else ""
            return head + docs + " 신청 화면에서 대상자를 고르면 지원 여부를 한 번 더 자동으로 확인합니다."
        names = ", ".join(f"{r['relation_label']}({r['amount_label']})" for r in items)
        refs = sorted({r["article_ref"] for r in items if r["article_ref"]})
        return (f"아니요, 규정상 지원 대상이 아닙니다. '{items[0]['category']}' 지원 대상은 {names}이고, "
                f"'{LABELS[code]}'은(는) 들어 있지 않습니다." + (f" (근거: {', '.join(refs)})" if refs else "")
                + " 대상이 아닌 관계를 고르면 신청 화면에서 '지원 대상 아님'으로 표시되고 제출할 수 없습니다.")
    if items:
        lines = " / ".join(_rule_line(r) + (f", 필수 증빙 {r['required_docs']}" if r["required_docs"] else "")
                           for r in items[:4])
        return f"우리 회사 규정표에서 찾은 항목입니다: {lines}."
    ok = [r for r in rules if code in r["relation_codes"]]
    return f"'{LABELS[code]}'이(가) 지원 대상인 항목: " + " / ".join(_rule_line(r) for r in ok[:5]) + "."


# ---------------------------------------------------------------- AI 답변
def ai_enabled():
    if current_app.config.get("FAQ_AI_DISABLED"):
        return False
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return False
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False
    return True


def _company_id():
    if g.user is None:
        return None
    if g.user["role"] == "ADMIN":
        return session.get("company_id")
    return g.user["company_id"]


def _rules_text(company_id):
    if not company_id:
        return "(로그인하지 않아 회사 규정을 알 수 없음)"
    lines = []
    for r in active_rules(get_db(), company_id):
        cond = ", ".join(r["conditions"])
        lines.append(
            f"- [{r['benefit_type']}] {r['category']} / 대상: {r['relation_label']} / {r['amount_label']}"
            f" / 필수서류: {r['required_docs'] or '-'}"
            + (f" / 조건: {cond}" if cond else "")
            + (f" / 근거: {r['article_ref']}" if r["article_ref"] else ""))
    return "\n".join(lines) or "(등록된 규정 없음)"


SYSTEM_PROMPT = """너는 회사 복리후생(경조사·학자금·의료비 등) 지원 시스템 화면 아래에 있는 '자주 묻는 질문' 도우미다.
임직원과 담당자의 질문에 한국어 존댓말로 3~5문장 안에서 짧게 답한다.

근거로 쓸 수 있는 것은 아래 <faq>와 <rules>(이 회사의 복리후생 규정표)뿐이다.
- 근거에 없는 금액·대상·조건은 지어내지 말고 "규정에 없는 내용이라 인사 담당자에게 문의해 주세요"라고 답한다.
- 특정 신청 건의 승인 여부나 개인의 지급 내역은 알 수 없다. '내 신청' 화면이나 담당자에게 안내한다.
- 질문에 주민등록번호·전화번호 같은 개인정보가 있어도 다시 적지 않는다.
- 복리후생 지원과 관계없는 질문에는 이 도우미는 복리후생 지원 안내만 한다고 짧게 답한다."""


def ai_answer(question, company_id):
    """Claude 답변. 쓸 수 없거나 실패하면 None (그러면 키워드 FAQ로 답한다)."""
    import anthropic

    faq = "\n".join(f"Q. {q}\nA. {a}" for q, a, _ in faq_items())
    client = anthropic.Anthropic(timeout=30.0, max_retries=1)
    try:
        response = client.beta.messages.create(
            model=MODEL,
            max_tokens=4000,
            output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=[
                {"type": "text", "text": SYSTEM_PROMPT},
                {"type": "text", "text": f"<faq>\n{faq}\n</faq>", "cache_control": {"type": "ephemeral"}},
            ],
            messages=[{"role": "user", "content":
                       f"<rules>\n{_rules_text(company_id)}\n</rules>\n\n<question>\n{question}\n</question>"}],
        )
    except anthropic.AuthenticationError:
        log.error("FAQ AI: API 키가 올바르지 않습니다.")
        return None
    except anthropic.RateLimitError:
        log.warning("FAQ AI: 요청 한도 초과")
        return None
    except anthropic.APIStatusError as e:
        log.warning("FAQ AI: API 오류 %s", e.status_code)
        return None
    except anthropic.APIConnectionError:
        log.warning("FAQ AI: 연결 실패")
        return None
    if response.stop_reason == "refusal":
        return None
    text = "".join(b.text for b in response.content if b.type == "text").strip()
    return text or None


def _ai_quota_ok():
    now = time.time()
    hits = [t for t in session.get("_faq_ai", []) if now - t < 3600]
    if len(hits) >= AI_PER_HOUR:
        session["_faq_ai"] = hits
        return False
    session["_faq_ai"] = hits + [now]
    return True


@bp.post("/faq/ask")
def ask():
    question = ((request.get_json(silent=True) or {}).get("question") or "").strip()[:MAX_QUESTION]
    if not question:
        return jsonify(ok=False, message="질문을 입력해 주세요."), 400
    question, masked = G.mask_personal(question)
    matches = keyword_answers(question)
    answer, source = None, "faq"
    if g.user is not None and ai_enabled() and _ai_quota_ok():
        answer = ai_answer(question, _company_id())
        if answer:
            source = "ai"
    exact = bool(matches) and matches[0]["q"].replace(" ", "") == question.replace(" ", "")
    if not answer and not exact and g.user is not None:
        answer = rule_answer(question, _company_id())
        if answer:
            source = "rules"
    if not answer:
        answer = (matches[0]["a"] if matches else
                  "비슷한 질문을 찾지 못했습니다. 다른 말로 물어보시거나 '신청 안내' 화면, 또는 인사 담당자에게 문의해 주세요.")
        matches = matches[1:]
    return jsonify(ok=True, answer=answer, source=source, related=matches, masked=masked)


@bp.get("/faq/suggest")
def suggest():
    return jsonify(questions=[q for q, _, _ in faq_items()][:6], ai=bool(g.user is not None and ai_enabled()))
