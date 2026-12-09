"""복리후생(경조사·학자금·자기계발 등) 신청 예시 사례 넣기 (관리자 심사 연습용).

여러 부서·직급의 예시 임직원과 경조사 신청 사례를 만듭니다. 다시 실행하면 없는 사례만 넣고,
심사 대기 중인 사례가 반송(보완요청)·반려로 바뀌었으면 그 처리만 반영합니다.
각 사례는 관리자 심사 4단계 중 하나를 연습할 수 있게 짜여 있습니다.

  1. 지원 대상(자격 요건, 중복 수혜 여부) 확인
  2. 개인별 잔여 지원 한도·지원 가능 금액 확인
  3. 필수 증빙서류 첨부 여부와 서류 내용(일자·금액·대상자) 검토
  4. 승인 또는 반려·보완 요청

사용법 (프로젝트 폴더에서):
    .venv\\Scripts\\python.exe scripts\\seed_event_cases.py              # 내 PC SQLite
    .venv\\Scripts\\python.exe scripts\\seed_event_cases.py --supabase   # 배포 DB(Supabase)
    ... --reset   # 예시 사례를 지우고 다시 넣기
    ... --remove  # 예시 사례만 지우기

예시 임직원 사번은 이트너스 'S26', 삼트너스 'S27'로 시작합니다. (삼트너스 회사가 없으면 만듭니다) 비밀번호는 무작위 값이라 로그인할 수 없고,
직원 화면을 보고 싶으면 관리자 화면에서 비밀번호를 초기화하면 됩니다.
"""
import argparse
import secrets
import sys
import uuid
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from werkzeug.security import generate_password_hash  # noqa: E402

PREFIXES = ("S26", "S27")          # S26xx: 이트너스, S27xx: 삼트너스
COMPANY_OF_PREFIX = {"S26": "이트너스", "S27": "삼트너스"}
COMPANY_LIMITS = {"삼트너스": 800_000}  # 회사마다 연간 한도가 다를 수 있음을 보여주는 예시


def company_of(emp_no):
    return COMPANY_OF_PREFIX[emp_no[:3]]


EMPLOYEES = [
    # 사번, 이름, 부서, 직급, 입사일
    ("S2601", "김민준", "개발팀", "대리", "2021-03-02"),
    ("S2602", "이서연", "인사팀", "과장", "2018-07-16"),
    ("S2603", "박지훈", "영업팀", "차장", "2015-01-05"),
    ("S2604", "최유진", "경영지원팀", "사원", "2025-02-03"),
    ("S2605", "정해진", "영업팀", "부장", "2009-09-01"),
    ("S2606", "강도윤", "개발팀", "사원", "2024-08-19"),
    ("S2607", "윤채원", "경영지원팀", "차장", "2012-04-09"),
    ("S2608", "한예린", "영업팀", "사원", "2023-11-06"),
    ("S2609", "오준서", "개발팀", "과장", "2017-05-22"),
    ("S2610", "서지안", "인사팀", "사원", "2022-01-10"),
    ("S2611", "임도현", "개발팀", "대리", "2020-10-12"),
    ("S2612", "문가은", "경영지원팀", "대리", "2019-06-03"),
    ("S2613", "배준호", "영업팀", "과장", "2016-02-15"),
    ("S2614", "노경수", "인사팀", "부장", "2008-03-03"),
    ("S2615", "장서윤", "영업팀", "대리", "2021-07-05"),
    # 삼트너스
    ("S2701", "유하준", "개발팀", "대리", "2020-03-16"),
    ("S2702", "남지우", "인사팀", "과장", "2017-08-01"),
    ("S2703", "권서준", "영업팀", "부장", "2010-02-01"),
    ("S2704", "송예은", "경영지원팀", "사원", "2025-03-04"),
    ("S2705", "황민재", "개발팀", "사원", "2023-09-11"),
    ("S2706", "조아린", "영업팀", "대리", "2021-05-24"),
    # 규정 점검 예시 (가족관계·중복·대상 아님·근속·자동 반송)
    ("S2616", "신동하", "개발팀", "대리", "2019-04-01"),
    ("S2617", "구하늘", "영업팀", "과장", "2014-03-03"),
    ("S2618", "탁수빈", "경영지원팀", "사원", "2024-01-08"),
    ("S2619", "길태오", "개발팀", "과장", "2016-06-01"),
    ("S2620", "길나래", "인사팀", "대리", "2019-09-02"),
    ("S2707", "백승민", "영업팀", "대리", "2020-07-01"),
    ("S2708", "피유나", "개발팀", "사원", "2026-09-01"),
]

RRN_RETURN = ("증빙서류에 주민등록번호 뒷자리가 가려지지 않은 채 노출되어 있습니다. "
              "개인정보 보호를 위해 주민등록번호 뒷자리를 가린(마스킹) 서류로 다시 제출해 주세요. "
              "(발급 시 '주민등록번호 뒷자리 비공개' 선택 가능)")


def missing_docs_reason(missing, required):
    """필수 증빙서류가 1가지라도 빠졌을 때의 반송 사유."""
    last = missing[-1][-1]
    josa = "이" if "가" <= last <= "힣" and (ord(last) - 0xAC00) % 28 else "가"   # 받침 있으면 '이'
    return (f"필수 증빙서류 중 {', '.join(missing)}{josa} 누락되어 반송합니다. "
            f"누락된 서류를 첨부해 다시 제출해 주세요. (이 항목의 필수 서류: {required})")

# 증빙 PDF는 영문으로 적습니다(기본 PDF 글꼴에 한글이 없어서). 줄 목록.
CASES = [
    {
        "emp": "S2601", "policy": ("결혼", "본인"), "event_date": "2026-11-28",
        "status": "SUBMITTED", "submitted_at": "2026-12-01 09:12:44",
        "reason": "본인 결혼(2026-11-28, 서울 강남구 예식장). 청첩장과 혼인관계증명서 첨부합니다.",
        "docs": [
            ("청첩장.pdf", ["[SAMPLE] Wedding Invitation",
                            "Groom: KIM MINJUN / Bride: PARK SOYEON",
                            "Date: 2026-11-28 (Sat) 12:30", "Venue: Gangnam-gu, Seoul"]),
            ("혼인관계증명서.pdf", ["[SAMPLE] Marriage Certificate",
                                "Name: KIM MINJUN", "Spouse: PARK SOYEON",
                                "Report date: 2026-12-01"]),
        ],
        "point": "4단계 · 서류 완비, 바로 승인 가능한 정상 건",
    },
    {
        "emp": "S2602", "policy": ("출산", "본인·배우자"), "event_date": "2026-11-15",
        "status": "SUBMITTED", "submitted_at": "2026-11-24 14:03:10",
        "reason": "본인 출산(첫째, 2026-11-15). 출생증명서 첨부.",
        "docs": [
            ("출생증명서.pdf", ["[SAMPLE] Birth Certificate",
                             "Child: PARK HAYUN", "Date of birth: 2026-11-15",
                             "Mother: LEE SEOYEON / Father: PARK JIHOON"]),
        ],
        "point": "1단계 · 아래 박지훈 차장 건과 같은 출산(부부 사내 근무) — 중복 수혜 확인",
    },
    {
        "emp": "S2603", "policy": ("출산", "본인·배우자"), "event_date": "2026-11-15",
        "status": "SUBMITTED", "submitted_at": "2026-12-02 10:47:31",
        "reason": "배우자(인사팀 이서연 과장) 출산. 가족관계증명서 첨부합니다.",
        "docs": [
            ("가족관계증명서.pdf", ["[SAMPLE] Family Relation Certificate",
                                "Principal: PARK JIHOON",
                                "Spouse: LEE SEOYEON", "Child: PARK HAYUN (2026-11-15)"]),
        ],
        "point": "1단계 · 부부가 같은 출산 건을 각각 신청 — 회사 규정상 1회 지원이면 반려",
    },
    {
        "emp": "S2604", "policy": ("조의", "부모·배우자"), "event_date": "2026-12-02",
        "status": "SUPPLEMENT", "submitted_at": "2026-12-05 08:55:02", "reviewed_at": "2026-12-07 10:35:00",
        "reason": "부친상(2026-12-02). 경황이 없어 부고장만 먼저 올립니다.",
        "reject_reason": missing_docs_reason(["가족관계증명서"], "사망진단서 또는 부고장, 가족관계증명서"),
        "docs": [
            ("부고장.pdf", ["[SAMPLE] Obituary Notice",
                          "Deceased: CHOI JONGHO", "Date of death: 2026-12-02",
                          "Chief mourner: CHOI YUJIN (daughter)"]),
        ],
        "point": "3·4단계 · 필수서류(가족관계증명서) 누락 — 반송(보완요청)",
    },
    {
        "emp": "S2605", "policy": ("결혼", "자녀"), "event_date": "2026-03-14",
        "status": "APPROVED", "submitted_at": "2026-03-16 11:20:00", "reviewed_at": "2026-03-17 15:02:11",
        "reason": "장녀 결혼.",
        "docs": [
            ("청첩장.pdf", ["[SAMPLE] Wedding Invitation", "Bride: JUNG SUAH",
                          "Date: 2026-03-14 (Sat) 11:00"]),
            ("가족관계증명서.pdf", ["[SAMPLE] Family Relation Certificate",
                                "Principal: JUNG HAEJIN", "Child: JUNG SUAH"]),
        ],
        "point": "(지급 완료 이력) 정해진 부장 올해 사용분",
    },
    {
        "emp": "S2605", "policy": ("조의", "부모·배우자"), "event_date": "2026-06-20",
        "status": "APPROVED", "submitted_at": "2026-06-24 09:01:45", "reviewed_at": "2026-06-24 16:40:30",
        "reason": "모친상.",
        "docs": [
            ("부고장.pdf", ["[SAMPLE] Obituary Notice", "Deceased: KIM OKSOON",
                          "Date of death: 2026-06-20"]),
            ("가족관계증명서.pdf", ["[SAMPLE] Family Relation Certificate",
                                "Principal: JUNG HAEJIN", "Mother: KIM OKSOON"]),
        ],
        "point": "(지급 완료 이력) 정해진 부장 올해 사용분",
    },
    {
        "emp": "S2605", "policy": ("회갑·칠순", "부모"), "event_date": "2026-11-30",
        "status": "SUBMITTED", "submitted_at": "2026-12-03 13:15:27",
        "reason": "부친 칠순(2026-11-30).",
        "docs": [
            ("가족관계증명서.pdf", ["[SAMPLE] Family Relation Certificate",
                                "Principal: JUNG HAEJIN",
                                "Father: JUNG MYUNGSIK (born 1956-11-30)"]),
        ],
        "point": "2단계 · 올해 800,000P 사용, 잔여 200,000P = 신청액 — 한도 딱 맞음",
    },
    {
        "emp": "S2606", "policy": ("조의", "조부모·형제자매"), "event_date": "2026-11-20",
        "status": "REVIEWING", "submitted_at": "2026-11-27 17:32:08",
        "reason": "외조모상(2026-11-20).",
        "docs": [
            ("부고장.pdf", ["[SAMPLE] Obituary Notice", "Deceased: LEE BOKSUN",
                          "Date of death: 2026-11-02",
                          "Grandson: KANG DOYUN"]),
            ("가족관계증명서.pdf", ["[SAMPLE] Family Relation Certificate",
                                "Principal: KANG DOYUN", "Mother: LEE MIKYUNG"]),
        ],
        "point": "3단계 · 부고장 사망일(11-02)과 신청 발생일(11-20) 불일치 — 확인 필요",
    },
    {
        "emp": "S2607", "policy": ("결혼", "자녀"), "event_date": "2026-12-12",
        "status": "SUBMITTED", "submitted_at": "2026-12-04 10:05:51",
        "reason": "장남 결혼 예정(2026-12-12). 청첩장, 가족관계증명서 첨부.",
        "docs": [
            ("청첩장.pdf", ["[SAMPLE] Wedding Invitation", "Groom: YOON JAEHYUK",
                          "Date: 2026-12-12 (Sat) 13:00"]),
            ("가족관계증명서.pdf", ["[SAMPLE] Family Relation Certificate",
                                "Principal: YOON CHAEWON", "Child: YOON JAEHYUK"]),
        ],
        "point": "4단계 · 예식 전 사전 신청, 서류 완비 — 승인 가능",
    },
    {
        "emp": "S2608", "policy": ("결혼", "본인"), "event_date": "2026-10-10",
        "status": "SUPPLEMENT", "submitted_at": "2026-10-20 09:40:12", "reviewed_at": "2026-10-21 11:18:45",
        "reason": "본인 결혼.",
        "reject_reason": "청첩장의 신랑·신부 성명이 신청자와 일치하지 않습니다. 혼인관계증명서를 추가로 제출해 주세요.",
        "docs": [
            ("청첩장.pdf", ["[SAMPLE] Wedding Invitation",
                          "Groom: SONG MINHO / Bride: HAN YERIN (?)",
                          "Date: 2026-10-10 (Sat) 14:00"]),
        ],
        "point": "4단계 · 보완 요청 후 직원 재제출 대기 중",
    },
    {
        "emp": "S2609", "policy": ("조의", "부모·배우자"), "event_date": "2026-11-11",
        "status": "REJECTED", "submitted_at": "2026-11-14 15:22:39", "reviewed_at": "2026-11-16 10:03:17",
        "reason": "배우자 조부상.",
        "reject_reason": "배우자의 조부모는 '조의(부모·배우자)' 지원 대상이 아니며, 현재 규정에 해당 항목이 없습니다.",
        "docs": [
            ("부고장.pdf", ["[SAMPLE] Obituary Notice", "Deceased: BAEK SEUNGHO",
                          "Date of death: 2026-11-11",
                          "Grandson-in-law: OH JUNSEO"]),
        ],
        "point": "1단계 · 자격 요건 미충족(대상자 범위 밖) — 반려 완료",
    },
    {
        "emp": "S2610", "policy": ("출산", "본인·배우자"), "event_date": "2026-10-25",
        "status": "APPROVED", "submitted_at": "2026-10-30 10:11:12", "reviewed_at": "2026-10-31 14:25:00",
        "reason": "배우자 출산(둘째).",
        "docs": [
            ("출생증명서.pdf", ["[SAMPLE] Birth Certificate", "Child: SEO YUNA",
                             "Date of birth: 2026-10-25", "Father: SEO JIAN"]),
        ],
        "point": "4단계 · 승인·지급 완료",
    },
    {
        "emp": "S2611", "policy": ("회갑·칠순", "부모"), "event_date": "2026-11-08",
        "status": "REVIEWING", "submitted_at": "2026-11-28 16:44:03",
        "reason": "모친 회갑(2026-11-08). 가족관계증명서 첨부.",
        "docs": [
            ("가족관계증명서.pdf", ["[SAMPLE] Family Relation Certificate",
                                "Principal: LIM DOHYUN",
                                "Mother: CHO EUNHEE (born 1966-11-08)"]),
        ],
        "point": "3단계 · 생년월일로 회갑 여부 확인 — 서류 적정",
    },
    # 개인정보 보호: 주민등록번호 뒷자리 미마스킹 → 반송(보완요청)
    # 예시 번호는 모두 실제로 쓰이지 않는 가짜 번호입니다.
    {
        "emp": "S2612", "policy": ("결혼", "본인"), "event_date": "2026-11-22",
        "status": "SUPPLEMENT", "submitted_at": "2026-12-04 15:48:20", "reviewed_at": "2026-12-07 10:12:05",
        "reason": "본인 결혼(2026-11-22). 혼인관계증명서 첨부합니다.",
        "reject_reason": RRN_RETURN,
        "docs": [
            ("혼인관계증명서.pdf", ["[SAMPLE] Marriage Certificate",
                                "Name: MOON GAEUN   RRN: 950812-2000000",
                                "Spouse: LEE JUNHO   RRN: 940305-1000000",
                                "Report date: 2026-11-24",
                                "* RRN back digits NOT masked"]),
        ],
        "point": "3·4단계 · 주민번호 뒷자리 미마스킹 — 개인정보 보호로 반송(보완요청)",
    },
    {
        "emp": "S2613", "policy": ("조의", "조부모·형제자매"), "event_date": "2026-11-29",
        "status": "SUPPLEMENT", "submitted_at": "2026-12-05 09:30:41", "reviewed_at": "2026-12-07 10:20:33",
        "reason": "조부상(2026-11-29). 부고장, 가족관계증명서 첨부.",
        "reject_reason": RRN_RETURN + " 부고장은 문제없으며, 가족관계증명서만 다시 올려 주시면 됩니다.",
        "docs": [
            ("부고장.pdf", ["[SAMPLE] Obituary Notice", "Deceased: BAE YOUNGCHUL",
                          "Date of death: 2026-11-29", "Grandson: BAE JUNHO"]),
            ("가족관계증명서.pdf", ["[SAMPLE] Family Relation Certificate (detailed)",
                                "Principal: BAE JUNHO     RRN: 880420-1000000",
                                "Father: BAE SANGWOO      RRN: 600715-1000000",
                                "Grandfather: BAE YOUNGCHUL  RRN: 351102-1000000",
                                "* RRN back digits NOT masked"]),
        ],
        "point": "3·4단계 · 가족관계증명서 주민번호 뒷자리 노출 — 반송(보완요청)",
    },
    # 필수 증빙서류 중 1가지라도 누락 → 반송(보완요청)
    {
        "emp": "S2614", "policy": ("결혼", "자녀"), "event_date": "2026-12-19",
        "status": "SUPPLEMENT", "submitted_at": "2026-12-06 11:02:37", "reviewed_at": "2026-12-07 10:41:18",
        "reason": "차녀 결혼 예정(2026-12-19). 청첩장 첨부합니다.",
        "reject_reason": missing_docs_reason(["가족관계증명서"], "청첩장, 가족관계증명서"),
        "docs": [
            ("청첩장.pdf", ["[SAMPLE] Wedding Invitation", "Bride: NOH JIWOO",
                          "Date: 2026-12-19 (Sat) 12:00"]),
        ],
        "point": "3·4단계 · 자녀 관계 확인 서류(가족관계증명서) 누락 — 반송(보완요청)",
    },
    {
        "emp": "S2615", "policy": ("조의", "조부모·형제자매"), "event_date": "2026-12-01",
        "status": "SUPPLEMENT", "submitted_at": "2026-12-06 16:25:09", "reviewed_at": "2026-12-07 10:47:52",
        "reason": "조모상(2026-12-01). 가족관계증명서 첨부.",
        "reject_reason": missing_docs_reason(["부고장"], "부고장, 가족관계증명서"),
        "docs": [
            ("가족관계증명서.pdf", ["[SAMPLE] Family Relation Certificate",
                                "Principal: JANG SEOYUN", "Father: JANG KIHO"]),
        ],
        "point": "3·4단계 · 부고장 누락 — 반송(보완요청)",
    },
    # ------------------------------------------------ 삼트너스 (연간 한도 800,000원)
    {
        "emp": "S2701", "policy": ("결혼", "본인"), "event_date": "2026-11-21",
        "status": "SUBMITTED", "submitted_at": "2026-12-02 09:31:15",
        "reason": "본인 결혼(2026-11-21). 청첩장 첨부합니다.",
        "docs": [("청첩장.pdf", ["[SAMPLE] Wedding Invitation", "Groom: YOO HAJUN / Bride: KIM NARA",
                                "Date: 2026-11-21 (Sat) 13:00"])],
        "point": "4단계 · 서류 완비 — 승인 가능 (한도 800,000원 중 200,000원 사용)",
    },
    {
        "emp": "S2702", "policy": ("출산", "본인·배우자"), "event_date": "2026-11-30",
        "status": "REVIEWING", "submitted_at": "2026-12-03 14:20:44",
        "reason": "배우자 출산(첫째).",
        "docs": [("출생증명서.pdf", ["[SAMPLE] Birth Certificate", "Child: NAM SEOA",
                                 "Date of birth: 2026-11-30", "Father: NAM JIWOO"])],
        "point": "3단계 · 출생증명서 확인 중",
    },
    {
        "emp": "S2703", "policy": ("조의", "부모·배우자"), "event_date": "2026-11-25",
        "status": "SUBMITTED", "submitted_at": "2026-12-01 08:48:02",
        "reason": "부친상(2026-11-25). 부고장, 가족관계증명서 첨부.",
        "docs": [("부고장.pdf", ["[SAMPLE] Obituary Notice", "Deceased: KWON YONGSU",
                               "Date of death: 2026-11-25", "Chief mourner: KWON SEOJUN (son)"]),
                 ("가족관계증명서.pdf", ["[SAMPLE] Family Relation Certificate",
                                     "Principal: KWON SEOJUN", "Father: KWON YONGSU"])],
        "point": "2단계 · 올해 300,000원 사용, 잔여 500,000원 = 신청액 — 한도 딱 맞음",
    },
    {
        "emp": "S2704", "policy": ("조의", "조부모·형제자매"), "event_date": "2026-12-03",
        "status": "SUPPLEMENT", "submitted_at": "2026-12-05 17:05:30", "reviewed_at": "2026-12-07 11:02:10",
        "reason": "조모상(2026-12-03).",
        "reject_reason": missing_docs_reason(["부고장"], "부고장, 가족관계증명서"),
        "docs": [("가족관계증명서.pdf", ["[SAMPLE] Family Relation Certificate",
                                     "Principal: SONG YEEUN", "Father: SONG DAEHO"])],
        "point": "3·4단계 · 부고장 누락 — 반송(보완요청)",
    },
    {
        "emp": "S2705", "policy": ("회갑·칠순", "부모"), "event_date": "2026-11-14",
        "status": "APPROVED", "submitted_at": "2026-11-17 10:12:00", "reviewed_at": "2026-11-18 16:30:00",
        "reason": "부친 회갑(2026-11-14).",
        "docs": [("가족관계증명서.pdf", ["[SAMPLE] Family Relation Certificate",
                                     "Principal: HWANG MINJAE", "Father: HWANG SEOKJIN (born 1966-11-14)"])],
        "point": "4단계 · 승인·지급 완료",
    },
    {
        "emp": "S2706", "policy": ("결혼", "본인"), "event_date": "2026-10-17",
        "status": "SUPPLEMENT", "submitted_at": "2026-10-22 13:44:19", "reviewed_at": "2026-10-23 09:15:42",
        "reason": "본인 결혼.",
        "reject_reason": RRN_RETURN,
        "docs": [("혼인관계증명서.pdf", ["[SAMPLE] Marriage Certificate",
                                     "Name: JO ARIN   RRN: 960214-2000000",
                                     "Spouse: PARK TAEYANG   RRN: 950630-1000000",
                                     "* RRN back digits NOT masked"])],
        "point": "3·4단계 · 주민번호 뒷자리 미마스킹 — 반송(보완요청)",
    },
]

# ---------------------------------------------------------------- 올해 이미 지원받은 이력
# 관리자 상세 화면의 '지원받은 금액'·'남은 금액'이 사람마다 다르게 보이도록,
# 예시 임직원 상당수에 올해 승인·지급된 경조사 이력을 넣습니다. (연간 한도 이트너스 1,000,000원, 삼트너스 800,000원)
_HIST_DOCS = {
    "결혼": [("청첩장.pdf", "Wedding Invitation"), ("가족관계증명서.pdf", "Family Relation Certificate")],
    "출산": [("출생증명서.pdf", "Birth Certificate")],
    "조의": [("부고장.pdf", "Obituary Notice"), ("가족관계증명서.pdf", "Family Relation Certificate")],
    "회갑·칠순": [("가족관계증명서.pdf", "Family Relation Certificate")],
}

# 사번, (구분, 대상), 발생일, 신청 사유      → 올해 지원받은 합계 / 현재 신청
PAST_PAYOUTS = [
    ("S2601", ("조의", "조부모·형제자매"), "2026-04-11", "조부상."),           # 200,000 / 결혼 500,000
    ("S2602", ("조의", "조부모·형제자매"), "2026-02-08", "외조모상."),         # 200,000 / 출산 300,000
    ("S2603", ("회갑·칠순", "부모"), "2026-05-23", "모친 회갑."),               # 400,000 / 출산 300,000
    ("S2603", ("조의", "조부모·형제자매"), "2026-08-30", "조모상."),
    ("S2604", ("조의", "조부모·형제자매"), "2026-09-14", "외조부상."),         # 200,000 / 조의 500,000(반송)
    ("S2606", ("결혼", "본인"), "2026-05-16", "본인 결혼."),                    # 500,000 / 조의 200,000
    ("S2607", ("회갑·칠순", "부모"), "2026-01-24", "부친 칠순."),               # 400,000 / 결혼 300,000
    ("S2607", ("조의", "조부모·형제자매"), "2026-07-03", "시조모상."),
    ("S2609", ("출산", "본인·배우자"), "2026-02-27", "배우자 출산."),           # 300,000 / (반려)
    ("S2610", ("조의", "조부모·형제자매"), "2026-03-19", "조부상."),           # 500,000 (출산 포함)
    ("S2611", ("출산", "본인·배우자"), "2026-06-02", "배우자 출산(첫째)."),     # 500,000 / 회갑 200,000
    ("S2611", ("조의", "조부모·형제자매"), "2026-09-21", "외조부상."),
    ("S2613", ("회갑·칠순", "부모"), "2026-03-07", "모친 칠순."),               # 200,000 / 조의 200,000(반송)
    ("S2614", ("결혼", "자녀"), "2026-05-09", "장남 결혼."),                    # 300,000 / 결혼 300,000(반송)
    ("S2615", ("결혼", "본인"), "2026-03-28", "본인 결혼."),                    # 500,000 / 조의 200,000(반송)
    # 삼트너스 (한도 800,000)
    ("S2701", ("조의", "조부모·형제자매"), "2026-03-02", "외조부상."),         # 200,000 / 결혼 500,000
    ("S2702", ("회갑·칠순", "부모"), "2026-06-13", "모친 회갑."),               # 200,000 / 출산 300,000
    ("S2703", ("결혼", "자녀"), "2026-04-18", "장녀 결혼."),                    # 300,000 / 조의 500,000
]


def _past_case(emp, policy, event_date, reason):
    d = datetime.strptime(event_date, "%Y-%m-%d")
    sub = d.replace(day=min(d.day + 3, 28), hour=10, minute=15)
    rev = sub.replace(day=sub.day + 1 if sub.day < 28 else sub.day, hour=15, minute=30)
    return {
        "emp": emp, "policy": policy, "event_date": event_date, "status": "APPROVED",
        "submitted_at": f"{sub:%Y-%m-%d %H:%M:%S}", "reviewed_at": f"{rev:%Y-%m-%d %H:%M:%S}",
        "reason": reason,
        "docs": [(name, [f"[SAMPLE] {doc}", f"Employee no: {emp}", f"Event date: {event_date}"])
                 for name, doc in _HIST_DOCS[policy[0]]],
        "point": "(올해 지급 이력)",
    }


CASES += [_past_case(*p) for p in PAST_PAYOUTS]


# ---------------------------------------------------------------- 규정 점검 예시
# 규정표 보강: 비어 있는 칸만 채운다 (관리자가 이미 정한 값은 건드리지 않음)
RULE_SETTINGS = {
    "이트너스": {
        ("결혼", "본인"): dict(article_ref="경조금 지급규정 제4조 1항"),
        ("결혼", "자녀"): dict(max_count=2, article_ref="경조금 지급규정 제4조 2항"),
        ("출산", "본인·배우자"): dict(article_ref="경조금 지급규정 제5조"),
        ("조의", "부모·배우자"): dict(max_count=1, article_ref="경조금 지급규정 제6조 1항"),
        ("조의", "조부모·형제자매"): dict(max_count=1, article_ref="경조금 지급규정 제6조 2항"),
        ("회갑·칠순", "부모"): dict(max_count=2, article_ref="경조금 지급규정 제7조"),
    },
    "삼트너스": {
        ("결혼", "본인"): dict(article_ref="복리후생 규정 제12조"),
        ("조의", "부모·배우자"): dict(max_count=1, article_ref="복리후생 규정 제14조 1항"),
        ("회갑·칠순", "부모"): dict(min_tenure_months=12, article_ref="복리후생 규정 제15조 (근속 1년 이상)"),
    },
}
# 회사마다 다른 규정 예: 삼트너스는 '본인의' 숙부·고모 조의만 지원 (배우자 숙부는 대상 아님)
EXTRA_POLICIES = {
    "삼트너스": [dict(category="조의", target="숙부·고모", amount=100_000, required_docs="부고장, 가족관계증명서",
                     relations="UNCLE_AUNT", max_count=1, article_ref="복리후생 규정 제14조 3항 (본인의 숙부·고모)")],
}

# 인사시스템에서 받은 것처럼 등록하는 가족 (이름·생년월일은 모두 지어낸 예시)
# 사번: [(키, 관계, 이름, 생년월일, 현재 가족 여부)]
FAMILY = {
    "S2616": [("wife", "SPOUSE", "한소율", "1994-06-11", True)],
    "S2617": [("ex", "SPOUSE", "이지아", "1987-02-02", False),          # 이혼 → 비활성
              ("wife", "SPOUSE", "정다온", "1990-09-15", True)],
    "S2619": [("father", "PARENT", "길상철", "1958-03-21", True)],
    "S2620": [("father", "PARENT", "길상철", "1958-03-21", True)],      # 같은 아버지 (사내 남매)
    "S2707": [("wife", "SPOUSE", "문하린", "1992-12-01", True),
              ("w_uncle", "SPOUSE_UNCLE_AUNT", "윤기석", "1955-01-30", True)],
    "S2708": [("mother", "PARENT", "피정민", "1966-04-04", True)],
    "S2609": [("son", "CHILD", "오시우", "2006-05-17", True)],
}

RRN_AUTO_RETURN = ("서류에서 가려지지 않은 주민등록번호 뒷자리가 확인되어 파일을 저장하지 않았습니다. "
                   "뒷자리를 가린 서류로 다시 올려 주세요.")

# who: 'self' 또는 FAMILY 키, partner: 본인 결혼의 혼인 상대(FAMILY 키)
RULE_CASES = [
    {
        "emp": "S2616", "policy": ("결혼", "본인"), "event_date": "2026-02-14", "who": "self", "partner": "wife",
        "status": "APPROVED", "submitted_at": "2026-02-17 10:15:00", "reviewed_at": "2026-02-18 15:30:00",
        "reason": "본인 결혼.", "docs": [("청첩장.pdf", ["[SAMPLE] Wedding Invitation",
                                                      "Groom: SHIN DONGHA / Bride: HAN SOYUL"])],
        "point": "(지급 이력) 한소율과의 결혼 — 지급 완료",
    },
    {
        "emp": "S2616", "policy": ("결혼", "본인"), "event_date": "2026-11-29", "who": "self", "partner": "wife",
        "status": "SUBMITTED", "submitted_at": "2026-12-03 11:20:07",
        "reason": "본인 결혼식(2026-11-29). 혼인신고는 2월에 했고 예식을 이번에 올렸습니다.",
        "docs": [("청첩장.pdf", ["[SAMPLE] Wedding Invitation", "Groom: SHIN DONGHA / Bride: HAN SOYUL",
                                "Date: 2026-11-29 (Sun) 11:00"])],
        "point": "규정 점검 · 같은 배우자로 두 번째 결혼 축하금 — '중복 지원' 차단 (승인 불가)",
    },
    {
        "emp": "S2617", "policy": ("결혼", "본인"), "event_date": "2019-05-11", "who": "self", "partner": "ex",
        "status": "APPROVED", "submitted_at": "2019-05-14 10:15:00", "reviewed_at": "2019-05-15 15:30:00",
        "reason": "본인 결혼.", "docs": [("청첩장.pdf", ["[SAMPLE] Wedding Invitation",
                                                      "Groom: KOO HANEUL / Bride: LEE JIA"])],
        "point": "(지급 이력) 2019년 이지아와의 결혼",
    },
    {
        "emp": "S2617", "policy": ("결혼", "본인"), "event_date": "2026-12-05", "who": "self", "partner": "wife",
        "status": "SUBMITTED", "submitted_at": "2026-12-07 09:40:51",
        "reason": "본인 재혼(2026-12-05). 청첩장과 혼인관계증명서 첨부합니다.",
        "docs": [("청첩장.pdf", ["[SAMPLE] Wedding Invitation", "Groom: KOO HANEUL / Bride: JUNG DAON",
                                "Date: 2026-12-05 (Sat) 13:00"]),
                 ("혼인관계증명서.pdf", ["[SAMPLE] Marriage Certificate", "Name: KOO HANEUL",
                                     "Spouse: JUNG DAON", "RRN: 830317-1******"])],
        "point": "규정 점검 · 다른 배우자와의 재혼 — 중복 아님, 예전 이력만 '확인 필요'로 표시",
    },
    {
        "emp": "S2618", "policy": ("출산", "본인·배우자"), "event_date": "2026-12-01", "who": "self",
        "status": "SUPPLEMENT", "submitted_at": "2026-12-04 13:05:44",
        "reason": "배우자 출산(2026-12-01). 출생증명서 첨부.",
        "reject_reason": "[자동 반송] 출생증명서.pdf: " + RRN_AUTO_RETURN,
        "docs": [], "returned": ["출생증명서.pdf"],
        "point": "OCR 자동 반송 · 주민번호 뒷자리 노출 — 원본은 저장하지 않고 가린 사본만 보기",
    },
    {
        "emp": "S2619", "policy": ("조의", "부모·배우자"), "event_date": "2026-12-03", "who": "father",
        "status": "SUBMITTED", "submitted_at": "2026-12-05 08:30:12",
        "reason": "부친상(2026-12-03). 부고장, 가족관계증명서 첨부.",
        "docs": [("부고장.pdf", ["[SAMPLE] Obituary Notice", "Deceased: GIL SANGCHEOL (1958-03-21)",
                              "Date of death: 2026-12-03", "Children: GIL TAEO, GIL NARAE"]),
                 ("가족관계증명서.pdf", ["[SAMPLE] Family Relation Certificate", "Principal: GIL TAEO",
                                     "Father: GIL SANGCHEOL (1958-03-21)"])],
        "point": "규정 점검 · 사내 남매가 같은 부친상 신청 — '다른 직원 신청' 확인 필요",
    },
    {
        "emp": "S2620", "policy": ("조의", "부모·배우자"), "event_date": "2026-12-03", "who": "father",
        "status": "SUBMITTED", "submitted_at": "2026-12-05 14:02:39",
        "reason": "부친상(2026-12-03). 오빠(개발팀 길태오)도 신청했습니다.",
        "docs": [("부고장.pdf", ["[SAMPLE] Obituary Notice", "Deceased: GIL SANGCHEOL (1958-03-21)",
                              "Date of death: 2026-12-03"]),
                 ("가족관계증명서.pdf", ["[SAMPLE] Family Relation Certificate", "Principal: GIL NARAE",
                                     "Father: GIL SANGCHEOL (1958-03-21)"])],
        "point": "규정 점검 · 위 길태오 건과 같은 대상자(이름·생년월일) — 동명이인이 아님을 생년월일로 확인",
    },
    {
        "emp": "S2707", "policy": ("조의", "숙부·고모"), "event_date": "2026-12-04", "who": "w_uncle",
        "status": "SUBMITTED", "submitted_at": "2026-12-06 10:11:26",
        "reason": "처숙부상(2026-12-04). 부고장 첨부합니다.",
        "docs": [("부고장.pdf", ["[SAMPLE] Obituary Notice", "Deceased: YOON KISEOK",
                              "Date of death: 2026-12-04", "Relation: wife's uncle"])],
        "point": "규정 점검 · 삼트너스는 본인의 숙부·고모만 지원 — 배우자 숙부는 '지원 대상 아님' 차단",
    },
    {
        "emp": "S2708", "policy": ("회갑·칠순", "부모"), "event_date": "2026-11-30", "who": "mother",
        "status": "SUBMITTED", "submitted_at": "2026-12-02 16:44:03",
        "reason": "모친 회갑(2026-11-30). 가족관계증명서 첨부.",
        "docs": [("가족관계증명서.pdf", ["[SAMPLE] Family Relation Certificate", "Principal: PI YUNA",
                                     "Mother: PI JEONGMIN (1966-04-04)"])],
        "point": "규정 점검 · 근속 1년 이상 조건 (입사 2026-09) — '근속 조건' 차단",
    },
    # 경조사 말고 다른 복리후생 (실비: 한도 안에서 실제 금액)
    {
        "emp": "S2609", "policy": ("자녀 대학 등록금", "자녀"), "event_date": "2026-11-20", "who": "son",
        "amount": 1_850_000, "status": "SUBMITTED", "submitted_at": "2026-12-01 10:02:11",
        "reason": "자녀 2학기 등록금 납입(2026-11-20). 등록금 납입증명서와 가족관계증명서 첨부.",
        "docs": [("등록금납입증명서.pdf", ["[SAMPLE] Tuition Payment Certificate", "Student: OH SIWOO",
                                       "Amount paid: KRW 1,850,000", "Date: 2026-11-20"]),
                 ("가족관계증명서.pdf", ["[SAMPLE] Family Relation Certificate", "Principal: OH JUNSEO",
                                     "Child: OH SIWOO (2006-05-17)"])],
        "point": "학자금 · 실비 1,850,000원 (한도 2,000,000원) — 납입증명서 금액과 일치하는지 확인",
    },
    {
        "emp": "S2702", "policy": ("교육·도서비", "본인"), "event_date": "2026-11-26", "who": "self",
        "amount": 128_000, "status": "SUBMITTED", "submitted_at": "2026-12-03 15:40:09",
        "reason": "정보처리기사 실기 대비 온라인 강의 수강료(2026-11-26). 영수증 첨부.",
        "docs": [("수강료영수증.pdf", ["[SAMPLE] Receipt", "Course: Engineer Information Processing",
                                    "Amount: KRW 128,000", "Date: 2026-11-26"])],
        "point": "자기계발 · 실비 128,000원 (한도 300,000원) — 영수증 금액 확인",
    },
]


def masked_preview_png(width=360, height=240):
    """OCR이 돌려준 '가린 사본' 예시: 글줄은 회색 막대, 주민번호 자리는 검은 칸 (Pillow 없이 PNG 생성)."""
    import struct
    import zlib

    rows = [[(255, 255, 255)] * width for _ in range(height)]

    def box(x0, y0, x1, y1, color):
        for y in range(y0, y1):
            for x in range(x0, x1):
                rows[y][x] = color

    box(24, 24, 220, 40, (120, 120, 120))                     # 제목
    for i, y in enumerate(range(64, 200, 24)):
        box(24, y, 24 + (300 if i % 2 else 240), y + 10, (200, 200, 200))
    box(150, 110, 250, 130, (20, 20, 20))                      # 가린 주민번호 뒷자리
    raw = b"".join(b"\x00" + bytes(c for px in r for c in px) for r in rows)

    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def seed_rules(db, company_ids):
    """규정표 빈칸 채우기, 경조사 외 복리후생 기본 항목, 회사별 추가 규정."""
    from welfare.db import DEFAULT_BENEFITS
    from welfare.regulations import join_codes, parse_target

    for cname, cid in company_ids.items():
        if not db.execute("SELECT 1 FROM event_policy WHERE company_id=? AND benefit_type != '경조사'",
                          (cid,)).fetchone():
            db.executemany(
                """INSERT INTO event_policy (company_id, benefit_type, category, target, amount, required_docs,
                                             amount_mode, relations) VALUES (?,?,?,?,?,?,?,?)""",
                [(cid, *b, join_codes(parse_target(b[2]))) for b in DEFAULT_BENEFITS])
            print(f"  {cname} 복리후생 기본 항목 추가: " + ", ".join(b[0] for b in DEFAULT_BENEFITS))
    for cname, rules in RULE_SETTINGS.items():
        for (cat, target), values in rules.items():
            for col, val in values.items():
                db.execute(f"UPDATE event_policy SET {col}=? WHERE company_id=? AND category=? AND target=? "
                           f"AND {col} IS NULL", (val, company_ids[cname], cat, target))
    for cname, rules in EXTRA_POLICIES.items():
        cid = company_ids[cname]
        for r in rules:
            if not db.execute("SELECT 1 FROM event_policy WHERE company_id=? AND category=? AND target=?",
                              (cid, r["category"], r["target"])).fetchone():
                db.execute("""INSERT INTO event_policy (company_id, category, target, amount, required_docs,
                                                        relations, max_count, article_ref)
                              VALUES (?,?,?,?,?,?,?,?)""",
                           (cid, r["category"], r["target"], r["amount"], r["required_docs"], r["relations"],
                            r["max_count"], r["article_ref"]))
                print(f"  {cname} 규정 추가: {r['category']}({r['target']})")


def seed_family(db, user_ids, user_company):
    """예시 가족을 인사시스템 연동(HR)으로 들어온 것처럼 등록. (사번, 키) → family_member.id"""
    members = {}
    for emp, rows in FAMILY.items():
        cid = user_company[emp]
        for key, rel, name, birth, active in rows:
            ref = f"SAMPLE-{emp}-{key}"
            row = db.execute("SELECT id FROM family_member WHERE company_id=? AND hr_ref=?", (cid, ref)).fetchone()
            members[(emp, key)] = row["id"] if row else db.execute(
                """INSERT INTO family_member (company_id, user_id, relation, name, birth_date, hr_ref, source,
                                              is_active) VALUES (?,?,?,?,?,?, 'HR', ?)""",
                (cid, user_ids[emp], rel, name, birth, ref, 1 if active else 0)).lastrowid
    return members


def seed_rule_cases(db, storage, S, admin_id, company_ids, user_ids, user_company):
    """가족·혼인 상대가 지정된 신청 사례 (관리자 화면 '규정 점검' 카드 연습용)."""
    seed_rules(db, company_ids)
    members = seed_family(db, user_ids, user_company)
    added = 0
    for c in RULE_CASES:
        pol = db.execute("SELECT id, amount FROM event_policy WHERE company_id=? AND category=? AND target=?",
                         (user_company[c["emp"]], *c["policy"])).fetchone()
        uid = user_ids[c["emp"]]
        if db.execute("SELECT 1 FROM application WHERE user_id=? AND policy_id=? AND event_date=?",
                      (uid, pol["id"], c["event_date"])).fetchone():
            continue
        kind = db.execute("SELECT benefit_type FROM event_policy WHERE id=?", (pol["id"],)).fetchone()[0]
        title = f"{kind} · {c['policy'][0]}({c['policy'][1]})"
        amount = c.get("amount", pol["amount"])
        if c["who"] == "self":
            ben_id, ben_rel = None, "SELF"
        else:
            ben_id = members[(c["emp"], c["who"])]
            ben_rel = next(f[1] for f in FAMILY[c["emp"]] if f[0] == c["who"])
        partner_id = members[(c["emp"], c["partner"])] if c.get("partner") else None
        app_id = db.execute(
            """INSERT INTO application (user_id, app_type, policy_id, event_date, amount, reason, status,
                                        reject_reason, reviewer_id, submitted_at, reviewed_at, created_at,
                                        beneficiary_id, beneficiary_relation, partner_id)
               VALUES (?, 'EVENT', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (uid, pol["id"], c["event_date"], amount, c["reason"], c["status"], c.get("reject_reason"),
             admin_id if c["status"] == "APPROVED" else None, c["submitted_at"], c.get("reviewed_at"),
             c["submitted_at"], ben_id, ben_rel, partner_id)).lastrowid
        for name, lines in c["docs"]:
            data = sample_pdf(lines)
            if c["status"] == "APPROVED":       # 처리가 끝난 건은 원본을 지운 상태로 둔다
                db.execute("""INSERT INTO attachment (application_id, original_name, stored_path, mime_type,
                                                      size_bytes, uploaded_at, deleted_at)
                              VALUES (?,?,'',?,?,?,?)""",
                           (app_id, name, "application/pdf", len(data), c["submitted_at"], c["reviewed_at"]))
                continue
            rel = f"{c['submitted_at'][:4]}/{app_id}/{uuid.uuid4().hex}.pdf"
            storage.save(rel, data, "application/pdf")
            db.execute("""INSERT INTO attachment (application_id, original_name, stored_path, mime_type,
                                                  size_bytes, uploaded_at) VALUES (?,?,?,?,?,?)""",
                       (app_id, name, rel, "application/pdf", len(data), c["submitted_at"]))
        for name in c.get("returned", []):
            S.save_returned(db, app_id, name, RRN_AUTO_RETURN, masked_preview_png(), "image/png")
            db.execute("INSERT INTO notification (user_id, message, link, created_at) VALUES (?,?,?,?)",
                       (uid, f"[자동 반송] {title}: 주민등록번호 뒷자리가 보이는 서류는 저장하지 않았습니다.",
                        f"/apply/{app_id}", c["submitted_at"]))
        if c["status"] == "APPROVED":
            db.execute("""INSERT INTO point_ledger (user_id, amount, tx_type, application_id, memo,
                                                    created_by, created_at) VALUES (?,?,'EVENT_PAY',?,?,?,?)""",
                       (uid, amount, app_id, title, admin_id, c["reviewed_at"]))
        elif c["status"] == "SUBMITTED":
            who = next(e[1] for e in EMPLOYEES if e[0] == c["emp"])
            S.notify_admins(db, f"{who}님의 신청 접수 (신청번호 {app_id})", f"/admin/applications/{app_id}")
        added += 1
        print(f"  #{app_id:<4} {c['emp']} {S.STATUS_LABELS[c['status']]:<5} {title:<22} {c['point']}")
    return added


# ---------------------------------------------------------------- 예시 증빙 PDF
def sample_pdf(lines):
    """기본 Helvetica 글꼴로 영문 몇 줄을 쓴 1쪽짜리 PDF."""
    def esc(s):
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    text = ["BT", "/F1 16 Tf", "72 760 Td", f"({esc(lines[0])}) Tj", "/F1 12 Tf"]
    for ln in lines[1:]:
        text += ["0 -24 Td", f"({esc(ln)}) Tj"]
    text += ["0 -48 Td", "(This is a sample document for review practice.) Tj", "ET"]
    stream = "\n".join(text).encode("latin-1")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


# ---------------------------------------------------------------- 넣기 / 지우기
def remove(db, storage):
    emp_nos = [e[0] for e in EMPLOYEES]
    users = db.execute(f"SELECT id FROM user WHERE emp_no IN ({','.join('?' * len(emp_nos))})",
                       emp_nos).fetchall()
    ids = [u["id"] for u in users]
    if not ids:
        return 0
    marks = ",".join("?" * len(ids))
    app_ids = [r["id"] for r in db.execute(
        f"SELECT id FROM application WHERE user_id IN ({marks})", ids).fetchall()]
    if app_ids:
        amarks = ",".join("?" * len(app_ids))
        for att in db.execute(f"SELECT stored_path FROM attachment WHERE application_id IN ({amarks})",
                              app_ids).fetchall():
            if att["stored_path"]:
                storage.delete(att["stored_path"])
        db.execute(f"DELETE FROM attachment WHERE application_id IN ({amarks})", app_ids)
        for rf in db.execute(f"SELECT preview_path FROM returned_file WHERE application_id IN ({amarks})",
                             app_ids).fetchall():
            if rf["preview_path"]:
                storage.delete(rf["preview_path"])
        db.execute(f"DELETE FROM returned_file WHERE application_id IN ({amarks})", app_ids)
        db.execute(f"DELETE FROM point_ledger WHERE application_id IN ({amarks})", app_ids)
        links = [f"/admin/applications/{i}" for i in app_ids]
        db.execute(f"DELETE FROM notification WHERE link IN ({','.join('?' * len(links))})", links)
        targets = [f"application:{i}" for i in app_ids]
        db.execute(f"DELETE FROM audit_log WHERE action IN ('APP_REJECT','APP_SUPPLEMENT') "
                   f"AND target IN ({','.join('?' * len(targets))})", targets)
    db.execute(f"DELETE FROM point_ledger WHERE user_id IN ({marks})", ids)
    db.execute(f"DELETE FROM notification WHERE user_id IN ({marks})", ids)
    if app_ids:
        db.execute(f"DELETE FROM application WHERE id IN ({amarks})", app_ids)
    db.execute(f"DELETE FROM family_member WHERE user_id IN ({marks})", ids)
    db.execute(f"DELETE FROM user WHERE id IN ({marks})", ids)
    return len(app_ids)


def _record_decision(db, S, admin_id, uid, app_id, title, c):
    """반려·보완요청 시 직원 알림과 감사 로그 (관리자 화면에서 처리할 때와 같은 기록)."""
    label = S.STATUS_LABELS[c["status"]]
    db.execute("INSERT INTO notification (user_id, message, link, created_at) VALUES (?,?,?,?)",
               (uid, f"[{label}] {title}: {c['reject_reason']}", f"/apply/{app_id}", c["reviewed_at"]))
    db.execute("""INSERT INTO audit_log (actor_id, action, target, detail, created_at) VALUES (?,?,?,?,?)""",
               (admin_id, "APP_REJECT" if c["status"] == "REJECTED" else "APP_SUPPLEMENT",
                f"application:{app_id}", c["reject_reason"], c["reviewed_at"]))


def seed(db, storage):
    from welfare import services as S

    """없는 예시 임직원·사례만 넣는다. 이미 있는 사례(같은 직원·규정·발생일)는 건너뛴다."""
    admin = db.execute("SELECT id FROM user WHERE role='ADMIN' AND is_active=1 ORDER BY id LIMIT 1").fetchone()
    admin_id = admin["id"] if admin else None

    from welfare.db import seed_company

    # 회사: 없으면 기본 부서·경조사 기준과 함께 만든다
    company_ids = {}
    for cname in dict.fromkeys(COMPANY_OF_PREFIX.values()):
        row = db.execute("SELECT id FROM company WHERE name=?", (cname,)).fetchone()
        company_ids[cname] = row["id"] if row else seed_company(db, cname)
        if not row:
            print(f"  회사 '{cname}'을(를) 만들었습니다.")
        if cname in COMPANY_LIMITS and not S.get_setting(db, S.limit_key(company_ids[cname])):
            S.set_setting(db, S.limit_key(company_ids[cname]), COMPANY_LIMITS[cname])

    user_ids, user_company, added = {}, {}, 0
    for emp_no, name, dept, pos, hire in EMPLOYEES:
        cid = company_ids[company_of(emp_no)]
        user_company[emp_no] = cid
        u = db.execute("SELECT id FROM user WHERE emp_no=?", (emp_no,)).fetchone()
        if u:
            user_ids[emp_no] = u["id"]
            continue
        d = db.execute("SELECT id FROM department WHERE company_id=? AND name=?", (cid, dept)).fetchone()
        dept_id = d["id"] if d else db.execute(
            "INSERT INTO department (company_id, name) VALUES (?,?)", (cid, dept)).lastrowid
        user_ids[emp_no] = db.execute(
            """INSERT INTO user (emp_no, name, department_id, position, hire_date, role,
                                 password_hash, must_change_pw, company_id) VALUES (?,?,?,?,?, 'EMPLOYEE', ?, 1, ?)""",
            (emp_no, name, dept_id, pos, hire, generate_password_hash(secrets.token_urlsafe(24)), cid)).lastrowid

    for c in CASES:
        pol = db.execute("SELECT id, amount FROM event_policy WHERE company_id=? AND category=? AND target=?",
                         (user_company[c["emp"]], *c["policy"])).fetchone()
        if pol is None:
            raise SystemExit(f"경조사 규정이 없습니다: {c['policy']}")
        uid = user_ids[c["emp"]]
        title = f"경조사 · {c['policy'][0]}({c['policy'][1]})"
        old = db.execute("SELECT id, status FROM application WHERE user_id=? AND policy_id=? AND event_date=?",
                         (uid, pol["id"], c["event_date"])).fetchone()
        if old:
            # 아직 심사 대기 중인 사례를 반송·반려로 바꾼 경우에만 처리 (관리자 '보완요청'과 같은 결과)
            if c["status"] in ("REJECTED", "SUPPLEMENT") and old["status"] in ("SUBMITTED", "REVIEWING"):
                db.execute("""UPDATE application SET status=?, reviewer_id=?, reviewed_at=?, reject_reason=?
                              WHERE id=?""",
                           (c["status"], admin_id, c["reviewed_at"], c["reject_reason"], old["id"]))
                _record_decision(db, S, admin_id, uid, old["id"], title, c)
                added += 1
                print(f"  #{old['id']:<4} {c['emp']} {S.STATUS_LABELS[c['status']]:<5} {title:<22} "
                      f"{c['point']}  (기존 건 처리)")
            continue
        decided = c["status"] in ("APPROVED", "REJECTED", "SUPPLEMENT")
        reviewer = admin_id if (decided or c["status"] == "REVIEWING") else None
        app_id = db.execute(
            """INSERT INTO application (user_id, app_type, policy_id, event_date, amount, reason, status,
                                        reject_reason, reviewer_id, submitted_at, reviewed_at, created_at)
               VALUES (?, 'EVENT', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (uid, pol["id"], c["event_date"], pol["amount"], c["reason"], c["status"],
             c.get("reject_reason"), reviewer, c["submitted_at"], c.get("reviewed_at"),
             c["submitted_at"])).lastrowid

        year = c["submitted_at"][:4]
        for name, lines in c["docs"]:
            data = sample_pdf(lines)
            rel = f"{year}/{app_id}/{uuid.uuid4().hex}.pdf"
            storage.save(rel, data, "application/pdf")
            db.execute("""INSERT INTO attachment (application_id, original_name, stored_path, mime_type,
                                                  size_bytes, uploaded_at) VALUES (?,?,?,?,?,?)""",
                       (app_id, name, rel, "application/pdf", len(data), c["submitted_at"]))

        link = f"/admin/applications/{app_id}"
        if c["status"] == "APPROVED":
            db.execute("""INSERT INTO point_ledger (user_id, amount, tx_type, application_id, memo,
                                                    created_by, created_at) VALUES (?,?,'EVENT_PAY',?,?,?,?)""",
                       (uid, pol["amount"], app_id, title, admin_id, c["reviewed_at"]))
        elif c["status"] in ("SUBMITTED", "REVIEWING"):
            name = next(e[1] for e in EMPLOYEES if e[0] == c["emp"])
            S.notify_admins(db, f"{name}님의 신청 접수 (신청번호 {app_id})", link)
        if c["status"] in ("REJECTED", "SUPPLEMENT"):
            _record_decision(db, S, admin_id, uid, app_id, title, c)
        added += 1
        print(f"  #{app_id:<4} {c['emp']} {S.STATUS_LABELS[c['status']]:<5} {title:<22} {c['point']}")
    return added + seed_rule_cases(db, storage, S, admin_id, company_ids, user_ids, user_company)


def main():
    p = argparse.ArgumentParser(description="경조사 신청 예시 사례 넣기")
    p.add_argument("--supabase", action="store_true", help=".env.supabase 의 배포 DB·Storage에 넣기")
    p.add_argument("--reset", action="store_true", help="기존 예시 사례를 지우고 다시 넣기")
    p.add_argument("--remove", action="store_true", help="예시 사례만 지우기")
    args = p.parse_args()

    overrides = {}
    if args.supabase:
        env = {}
        for line in (ROOT / ".env.supabase").read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
        for key in ("DATABASE_URL", "SUPABASE_URL", "SUPABASE_SECRET_KEY"):
            if not env.get(key):
                raise SystemExit(f".env.supabase 에 {key} 가 없습니다.")
            overrides[key] = env[key]

    from welfare import create_app, storage
    from welfare.db import get_db

    app = create_app(overrides)
    with app.app_context():
        db = get_db()
        print("대상:", "Supabase(배포 DB)" if args.supabase else app.config["DATABASE"])
        try:
            if args.remove or args.reset:
                print(f"예시 신청 {remove(db, storage)}건과 예시 임직원을 지웠습니다.")
            if not args.remove:
                added = seed(db, storage)
                print(f"경조사 신청 {added}건을 넣거나 처리했습니다. (예시 사례 전체 {len(CASES)}건, "
                      f"+ 규정 점검 {len(RULE_CASES)}건, {datetime.now():%Y-%m-%d %H:%M})" if added else "새로 넣거나 처리할 사례가 없습니다.")
            db.commit()
        except BaseException:
            db.rollback()
            raise


if __name__ == "__main__":
    main()
