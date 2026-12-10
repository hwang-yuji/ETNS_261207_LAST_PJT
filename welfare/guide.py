"""주요 반송·반려 사유 안내와 검토 도우미.

한 곳(GUIDE)에서 관리하는 사유를 세 군데에 쓴다.
  - 신청자: 신청 전 자가 점검 Q&A와 체크리스트
  - 관리자: 반송·반려 팝업의 사유 목록, 검토 도우미의 안내 문구 초안
검토 도우미는 신청 데이터로 화면에서만 초안을 만들고 저장하지 않는다.
초안에는 이름·사번·주민번호 같은 개인정보를 넣지 않는다.
"""
import re
from datetime import date

from . import services as S

# key, 사유 이름, 질문, 답변, 자가 점검 문장, 안내 문구
# 답변·점검·안내의 {docs} {limit} {deadline}은 화면에서 채운다.
GUIDE = [
    dict(key="mask", title="주민번호 미마스킹",
         q="주민등록번호가 보이는 서류를 그대로 올려도 되나요?",
         a="안 됩니다. 가장 많이 반송되는 사유입니다. 주민등록번호 뒷자리 7자리를 가린 뒤 찍거나 스캔해 "
           "올려 주세요. 가족관계증명서·주민등록등본은 발급할 때 '뒷자리 비공개'를 고르면 따로 가리지 "
           "않아도 됩니다.",
         check="서류에 보이는 주민등록번호 뒷자리를 모두 가렸습니다.",
         notice="개인정보 보호를 위해 주민등록번호 뒷자리를 가린 서류로 다시 올려 주세요."),
    dict(key="docs", title="필수서류 누락",
         q="어떤 서류를 내야 하나요? 하나만 내도 되나요?",
         a="지원 항목마다 필수 증빙서류가 정해져 있고, 하나라도 빠지면 반송됩니다. 신청 화면에서 지원 항목"
           "구분을 고르면 필수 증빙이 보입니다. '또는'으로 적힌 서류는 그중 하나만 내면 됩니다.",
         check="필수 증빙서류를 빠짐없이 첨부했습니다.",
         notice="필수 증빙서류({docs}) 중 빠진 서류가 있습니다. 모두 첨부해 다시 제출해 주세요."),
    dict(key="mismatch", title="서류 불일치",
         q="서류에 적힌 내용과 신청 내용이 조금 달라도 되나요?",
         a="신청자 이름, 대상자와의 관계, 날짜·금액이 서류와 같아야 합니다. 발생일은 서류에 적힌 날짜"
           "(예식일·출생일·사망일 등)로 입력해 주세요.",
         check="서류의 이름·관계·날짜가 신청 내용과 같습니다.",
         notice="증빙서류의 내용(이름·관계·날짜)이 신청 내용과 다릅니다. 확인 후 다시 제출해 주세요."),
    dict(key="unreadable", title="서류 판독 불가",
         q="휴대폰으로 찍은 사진을 올려도 되나요?",
         a="됩니다. 다만 글자가 흐리거나, 서류가 잘리거나, 빛이 반사돼 내용을 읽을 수 없으면 반송됩니다. "
           "밝은 곳에서 서류 전체가 한 장에 나오게 찍어 주세요. PDF·JPG·PNG, 파일당 10MB까지 올릴 수 있습니다.",
         check="서류 전체가 잘리지 않고 선명하게 보입니다.",
         notice="첨부한 서류가 흐리거나 잘려 내용을 확인할 수 없습니다. 선명한 파일로 다시 올려 주세요."),
    dict(key="limit", title="한도 초과",
         q="1년에 얼마까지 지원받을 수 있나요?",
         a="회사마다 1인당 연간 총 지원가능 금액이 있습니다. 홈 화면과 신청 화면의 지원 현황에서 남은 금액을 "
           "확인하세요. 남은 금액을 넘는 신청은 제출할 수 없습니다.",
         check="남은 지원 금액 안에서 신청합니다.",
         notice="올해 총 지원가능 금액 {limit}원 중 남은 금액을 넘어 지원할 수 없습니다."),
    dict(key="duplicate", title="중복 신청",
         q="반송된 신청을 새로 다시 신청해도 되나요?",
         a="같은 항목·같은 날짜의 신청은 한 번만 지원됩니다. 반송된 신청은 새로 신청하지 말고 "
           "'내 신청'에서 그 건을 열어 고친 뒤 재제출해 주세요.",
         check="같은 일로 이미 신청하거나 지원받은 건이 없습니다.",
         notice="같은 일로 이미 지원받은 내역이 있어 중복 지원할 수 없습니다."),
    dict(key="deadline", title="신청 기한 초과",
         q="경조사나 사용일이 지난 지 오래됐는데 신청할 수 있나요?",
         a="발생일(사용·납입일)로부터 {deadline}일 안에 신청해야 합니다. 기한이 지나면 신청할 수 없습니다.",
         check="발생일(사용·납입일)로부터 {deadline}일이 지나지 않았습니다.",
         notice="발생일(사용·납입일)로부터 {deadline}일이 지나 지원할 수 없습니다."),
    dict(key="eligibility", title="지원 대상 아님",
         q="어떤 복리후생을 받을 수 있나요?",
         a="회사 복리후생 규정표에 있는 항목만 지원됩니다(경조사·학자금·의료비 등 회사마다 다름). 목록에 없는 항목은 지원 대상이 "
           "아닙니다.",
         check="신청 화면의 지원 항목 목록에 있는 항목입니다.",
         notice="신청한 항목은 회사 복리후생 규정의 지원 대상이 아닙니다."),
]
GUIDE_BY_KEY = {item["key"]: item for item in GUIDE}

PRIVACY_QA = [
    ("사유·내용 칸에는 무엇을 적어야 하나요?",
     "신청 내용과 날짜만 간단히 적어 주세요. 예: '본인 결혼(2026-11-28), 청첩장 첨부'. "
     "주민등록번호·전화번호·계좌번호 같은 개인정보는 적지 마세요. 적더라도 주민등록번호와 전화번호는 "
     "저장할 때 자동으로 가려집니다."),
    ("올린 서류와 개인정보는 어떻게 쓰이나요?",
     "복리후생 지원 여부를 검토하는 데만 쓰이고, 담당 관리자만 볼 수 있습니다. 검토에 필요 없는 정보"
     "(주민등록번호 뒷자리 등)는 처음부터 올리지 않도록 가려 주세요."),
]


def fill(text, docs=None, limit=None, deadline=90):
    return text.format(docs=docs or "필수 증빙서류", limit=f"{limit:,}" if limit is not None else "-",
                       deadline=deadline)


def reason_options(docs, limit, deadline):
    """반송·반려 팝업의 사유 목록: (이름, 안내 문구)."""
    return [(g["title"], fill(g["notice"], docs, limit, deadline)) for g in GUIDE]


# ---------------------------------------------------------------- 개인정보 가리기
_RRN = re.compile(r"(?<!\d)(\d{6})\s*-?\s*([1-8])\d{6}(?!\d)")
_PHONE = re.compile(r"(?<!\d)(01[016789])[-\s.]?(\d{3,4})[-\s.]?(\d{4})(?!\d)")


def mask_personal(text):
    """주민등록번호 뒷자리와 휴대폰 번호 가운데 자리를 가린다. (가린 글, 가렸는지)"""
    if not text:
        return text, False
    masked = _RRN.sub(lambda m: f"{m.group(1)}-{m.group(2)}******", text)
    masked = _PHONE.sub(lambda m: f"{m.group(1)}-****-{m.group(3)}", masked)
    return masked, masked != text


# ---------------------------------------------------------------- 검토 도우미
def review_draft(app, usage, history, attachments, deadline_days, rules=()):
    """신청 1건의 4단계 검토 점검표와 안내 문구 초안 (개인정보 없이, 저장하지 않음).

    state: ok(통과) / warn(문제 있음) / manual(관리자가 직접 확인)
    """
    checks = []
    problems = []      # (GUIDE key, 반송 or 반려)

    def add(step, label, state, detail, key=None, decision=None):
        checks.append(dict(step=step, label=label, state=state, detail=detail))
        if state == "warn" and key:
            problems.append((key, decision))

    # 1단계: 지원 대상·중복·기한 (규정 점검 결과를 그대로 쓴다)
    for r in rules:
        state = {"ok": "ok", "block": "warn", "warn": "manual"}[r["state"]]
        detail = r["detail"] + (f" (근거: {r['article']})" if r["article"] else "")
        key = "duplicate" if r["key"] in ("duplicate", "partner") else "eligibility"
        add(1, r["label"], state, detail, key, "reject")
    if not any(r["key"] == "duplicate" for r in rules):     # 대상자 정보가 없는 예전 신청
        same = [h for h in history if h["policy_id"] == app["policy_id"]
                and h["status"] not in ("REJECTED", "CANCELED", "DRAFT")]
        same_day = [h for h in same if h["event_date"] == app["event_date"]]
        if same_day:
            add(1, "중복 신청", "warn", f"같은 구분·같은 날짜 신청이 있습니다 (신청번호 {same_day[0]['id']}).",
                "duplicate", "reject")
        elif same:
            add(1, "중복 신청", "manual",
                f"같은 항목 신청 이력이 {len(same)}건 있습니다. 다른 일(다른 경조사·다른 학기 등)인지 확인하세요.")
        else:
            add(1, "중복 신청", "ok", "같은 항목으로 지원받은 이력이 없습니다.")

    ev = S.parse_date(app["event_date"])
    sent = S.parse_date((app["submitted_at"] or "")[:10]) or date.today()
    if ev is None:
        add(1, "신청 기한", "manual", "발생일이 없습니다.")
    elif (sent - ev).days > deadline_days:
        add(1, "신청 기한", "warn", f"발생일로부터 {(sent - ev).days}일 뒤에 제출했습니다 (기한 {deadline_days}일).",
            "deadline", "reject")
    else:
        add(1, "신청 기한", "ok", f"발생일로부터 {(sent - ev).days}일 만에 제출했습니다.")

    # 2단계: 잔여 한도
    remaining = usage["limit"] - usage["approved"]
    if app["amount"] > remaining:
        add(2, "잔여 한도", "warn", f"남은 금액 {remaining:,}원 < 신청 금액 {app['amount']:,}원",
            "limit", "reject")
    else:
        add(2, "잔여 한도", "ok", f"남은 금액 {remaining:,}원 ≥ 신청 금액 {app['amount']:,}원")

    # 3단계: 서류 (파일 내용은 관리자가 직접 본다)
    docs = app["required_docs"] or "-"
    if not attachments:
        add(3, "필수 증빙서류", "warn", f"첨부 파일이 없습니다. 필수: {docs}", "docs", "supplement")
    else:
        add(3, "필수 증빙서류", "manual", f"파일 {len(attachments)}개 · 필수: {docs} — 빠진 서류가 없는지 확인하세요.")
    if attachments and all(a["ocr_status"] == "CLEAN" for a in attachments):
        add(3, "주민번호 가림", "ok", "OCR 자동 판독: 가려지지 않은 주민등록번호가 없습니다.")
    else:
        add(3, "주민번호 가림", "manual", "첨부 서류에 주민등록번호 뒷자리가 보이지 않는지 확인하세요.")
    add(3, "서류 내용 일치", "manual", "서류의 이름·관계·날짜가 신청 내용과 같은지 확인하세요.")
    _, leaked = mask_personal(app["reason"])
    if leaked:
        add(3, "사유 칸 개인정보", "warn", "신청 사유에 주민등록번호나 전화번호로 보이는 숫자가 있습니다.")

    # 4단계: 결과와 안내 문구 초안
    decision = "approve"
    if any(d == "reject" for _, d in problems):
        decision = "reject"
    elif problems:
        decision = "supplement"
    kind = (app["benefit_type"] if "benefit_type" in app.keys() else None) or "복리후생"
    title = f"{app['category']}({app['target']})" if app["category"] else kind
    if decision == "approve":
        notice = (f"신청하신 {title} {kind} 지원금 {app['amount']:,}원이 승인되었습니다. "
                  "지급 일정에 맞춰 지급됩니다.")
    else:
        verb = "반려" if decision == "reject" else "반송(보완 요청)"
        lines = [fill(GUIDE_BY_KEY[k]["notice"], app["required_docs"], usage["limit"], deadline_days)
                 for k in dict.fromkeys(k for k, _ in problems)]
        notice = (f"신청하신 {title} {kind} 지원금({app['amount']:,}원)을 검토한 결과, 아래 사유로 {verb}합니다.\n"
                  + "\n".join(f"- {line}" for line in lines))
        if decision == "supplement":
            notice += "\n'내 신청'에서 해당 건을 열어 보완한 뒤 다시 제출해 주세요."
    manual = sum(1 for c in checks if c["state"] == "manual")
    return dict(checks=checks, decision=decision, notice=notice, manual=manual)
