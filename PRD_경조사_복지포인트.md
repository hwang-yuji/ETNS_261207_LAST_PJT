# 개발요청서 (PRD) — 경조사·복지포인트 관리 시스템

| 항목 | 내용 |
|---|---|
| 문서 버전 | v1.0 |
| 작성일 | 2026-12-07 |
| 기술 스택 | Python 3.x / Flask / SQLite |
| 저장 폴더 | `C:\Users\SEC\Desktop\프로젝트` |
| 대상 사용자 | 관리자(인사·총무 담당), 일반 직원 |

---

## 1. 개요

### 1.1 배경
사내 경조사(결혼·출산·조의 등) 지원금과 복지포인트 신청을 현재 메일·종이 서류로 처리하고 있어 증빙 누락, 처리 지연, 잔액 관리 오류가 생긴다. 이를 웹 시스템으로 옮겨 신청부터 증빙 제출, 승인, 포인트 지급까지 한곳에서 처리한다.

### 1.2 목표
- 직원은 웹에서 경조사금·복지포인트를 신청하고 증빙 서류를 올린다.
- 관리자는 신청 건을 검토해 승인·반려하고, 승인되면 포인트가 자동으로 지급·차감된다.
- 관리자와 직원은 로그인과 권한을 분리해 각자 필요한 기능만 쓴다.
- 초기 비밀번호(12345)는 첫 로그인 때 반드시 바꾸게 해서 계정을 보호한다.

### 1.3 범위 밖 (이번 버전에서 하지 않음)
- 급여·회계 시스템 연동
- 외부 SSO(구글, MS 등) 로그인
- 모바일 앱 (반응형 웹으로 대응)

---

## 2. 사용자 및 권한

| 역할 | 설명 | 주요 권한 |
|---|---|---|
| **관리자 (ADMIN)** | 인사·총무 담당자 | 조직원 등록·수정·비활성화, 비밀번호 초기화, 신청 건 승인·반려, 포인트 수동 지급·회수, 경조사 기준표 관리, 전체 내역 조회·엑셀 다운로드 |
| **직원 (EMPLOYEE)** | 일반 임직원 | 본인 정보 조회, 비밀번호 변경, 경조사·복지포인트 신청, 증빙 업로드, 본인 신청 내역·포인트 잔액 조회 |

- 권한 확인은 **서버(Flask 데코레이터)** 에서 한다. 화면에서 메뉴를 숨기는 것만으로는 막은 것으로 보지 않는다.
- 직원이 관리자 URL(`/admin/*`)에 접근하면 403을 반환한다.
- 직원은 본인 신청 건과 본인 증빙 파일만 볼 수 있다.

---

## 3. 기능 요구사항

### 3.1 조직원 및 권한 관리 (관리자 / 직원 분리 로그인)

| ID | 기능 | 상세 | 우선순위 |
|---|---|---|---|
| ORG-01 | 분리 로그인 | 로그인 화면을 `/login`(직원), `/admin/login`(관리자)으로 나눈다. 관리자 화면에서는 ADMIN 계정만, 직원 화면에서는 EMPLOYEE 계정만 로그인된다. | 필수 |
| ORG-02 | 조직원 등록 | 관리자가 사번, 이름, 부서, 직급, 입사일, 이메일, 연락처, 역할을 입력해 등록한다. 등록하면 초기 비밀번호 `12345`가 설정된다. | 필수 |
| ORG-03 | 일괄 등록 | CSV 파일로 조직원을 한꺼번에 등록한다. 오류 행은 행 번호와 사유를 보여준다. | 권장 |
| ORG-04 | 조직원 수정 | 부서·직급·연락처·역할을 바꾼다. 사번은 바꿀 수 없다. | 필수 |
| ORG-05 | 퇴사·비활성화 | 계정을 삭제하지 않고 `is_active=0`으로 바꾼다. 비활성 계정은 로그인할 수 없고 신청 이력은 남는다. | 필수 |
| ORG-06 | 부서 관리 | 부서 추가·수정·삭제. 소속 직원이 있는 부서는 삭제할 수 없다. | 권장 |
| ORG-07 | 조직원 검색 | 이름, 사번, 부서, 재직 상태로 검색하고 페이지를 나눈다. | 필수 |
| ORG-08 | 권한 변경 | 직원을 관리자로(또는 반대로) 바꾼다. 마지막 남은 관리자는 강등할 수 없다. | 필수 |

### 3.2 로그인 및 계정 보안 (초기 비밀번호 12345)

| ID | 기능 | 상세 | 우선순위 |
|---|---|---|---|
| SEC-01 | 초기 비밀번호 | 신규 등록과 비밀번호 초기화 때 비밀번호를 `12345`로 설정하고 `must_change_pw=1`로 표시한다. | 필수 |
| SEC-02 | 첫 로그인 비밀번호 강제 변경 | `must_change_pw=1`이면 로그인 직후 비밀번호 변경 화면으로만 이동한다. 바꾸기 전에는 다른 페이지에 들어갈 수 없다. | 필수 |
| SEC-03 | 비밀번호 규칙 | 8자 이상, 영문·숫자·특수문자 중 2종 이상 조합. `12345`나 사번과 같은 값은 쓸 수 없다. 직전 비밀번호와 같으면 거부한다. | 필수 |
| SEC-04 | 비밀번호 저장 | `werkzeug.security`의 해시(pbkdf2 또는 scrypt)로만 저장한다. 평문 저장은 금지한다. | 필수 |
| SEC-05 | 로그인 실패 잠금 | 5회 연속 실패하면 계정을 15분 잠근다. 관리자가 잠금을 바로 풀 수 있다. | 필수 |
| SEC-06 | 비밀번호 초기화 | 관리자가 특정 직원의 비밀번호를 `12345`로 초기화한다(SEC-01 적용). 이 작업은 감사 로그에 남긴다. | 필수 |
| SEC-07 | 세션 관리 | Flask 세션 쿠키에 `HttpOnly`, `SameSite=Lax`를 설정하고 30분 동안 아무 동작이 없으면 로그아웃한다. 로그인할 때 세션을 새로 발급한다. | 필수 |
| SEC-08 | CSRF 방어 | 모든 POST 폼에 CSRF 토큰을 넣는다(Flask-WTF). | 필수 |
| SEC-09 | 감사 로그 | 로그인 성공·실패, 비밀번호 변경·초기화, 권한 변경, 승인·반려, 포인트 조정을 기록한다(누가, 언제, 무엇을, IP). | 필수 |
| SEC-10 | 비밀키 관리 | `SECRET_KEY`는 코드에 넣지 않고 환경변수나 `.env`에서 읽는다. `.env`는 `.gitignore`에 추가한다. | 필수 |

> **보안 참고:** `12345`는 누구나 짐작할 수 있는 값이다. SEC-02(강제 변경)와 SEC-05(잠금)가 함께 구현되어야 초기 비밀번호 정책을 안전하게 쓸 수 있다.

### 3.3 증빙 서류 및 신청 처리

#### 3.3.1 신청 유형

**경조사 지원금** (기준표는 관리자가 바꿀 수 있음, 아래는 예시 기본값)

| 구분 | 대상 | 지급 포인트(예시) | 필수 증빙 |
|---|---|---|---|
| 결혼 | 본인 | 500,000 | 청첩장 또는 혼인관계증명서 |
| 결혼 | 자녀 | 300,000 | 청첩장, 가족관계증명서 |
| 출산 | 본인·배우자 | 300,000 | 출생증명서 또는 가족관계증명서 |
| 조의 | 부모·배우자 | 500,000 | 사망진단서 또는 부고장, 가족관계증명서 |
| 조의 | 조부모·형제자매 | 200,000 | 부고장, 가족관계증명서 |
| 회갑·칠순 | 부모 | 200,000 | 가족관계증명서 |

**복지포인트 사용 신청**
- 항목: 건강검진, 자기계발(도서·교육), 여가·문화, 기타
- 직원이 쓴 영수증 금액만큼 잔액 안에서 정산을 신청한다.
- 연간 기본 포인트는 관리자가 연초에 일괄 지급한다(예: 1,000,000P).

#### 3.3.2 기능 목록

| ID | 기능 | 상세 | 우선순위 |
|---|---|---|---|
| REQ-01 | 신청서 작성 | 유형 선택 → 세부 구분 → 발생일, 금액(복지포인트), 사유 입력 → 증빙 첨부 → 제출. 경조사는 기준표 금액이 자동으로 채워진다. | 필수 |
| REQ-02 | 증빙 업로드 | 허용 형식은 PDF, JPG, PNG. 파일당 10MB, 건당 5개까지. 서버에서 확장자와 실제 파일 형식(매직넘버)을 모두 확인한다. | 필수 |
| REQ-03 | 파일 저장 | `uploads/<연도>/<신청ID>/` 경로에 UUID 파일명으로 저장한다. 원래 파일명은 DB에만 둔다. 업로드 폴더는 웹에서 바로 열리지 않게 하고 권한 확인 뒤 다운로드 라우트로만 내려준다. | 필수 |
| REQ-04 | 신청 기한 | 경조사는 발생일부터 90일 안에만 신청할 수 있다. 기한이 지나면 제출을 막고 안내 문구를 보여준다. | 필수 |
| REQ-05 | 중복 방지 | 같은 직원·같은 경조사 구분·같은 발생일의 신청은 다시 낼 수 없다(반려·취소 건 제외). | 필수 |
| REQ-06 | 임시저장 / 취소 | 제출 전에는 임시저장할 수 있다. `제출됨` 상태에서는 직원이 직접 취소할 수 있다. | 권장 |
| REQ-07 | 관리자 검토 목록 | 상태·유형·부서·기간으로 거르고, 오래된 순으로 정렬한다. 증빙은 미리보기로 확인한다. | 필수 |
| REQ-08 | 승인 | 승인하면 포인트 원장에 지급(경조사) 또는 차감(복지포인트 사용) 거래를 자동으로 만든다. 잔액이 모자라면 승인할 수 없다. | 필수 |
| REQ-09 | 반려 / 보완요청 | 반려와 보완요청 모두 사유 입력이 필수다. 보완요청을 받은 직원은 증빙을 다시 올리고 재제출한다. | 필수 |
| REQ-10 | 알림 | 상태가 바뀌면 직원 대시보드에 알림 배지를 띄운다. 이메일 발송은 선택 사항이다. | 권장 |
| REQ-11 | 내 신청 내역 | 직원은 본인 신청 목록, 상태, 반려 사유, 포인트 거래 내역, 현재 잔액을 본다. | 필수 |
| REQ-12 | 통계·다운로드 | 관리자는 월별·부서별·유형별 지급액을 보고 엑셀(CSV)로 내려받는다. | 권장 |
| REQ-13 | 포인트 수동 조정 | 관리자가 사유를 적고 포인트를 지급하거나 회수한다. 감사 로그에 남긴다. | 필수 |
| REQ-14 | 지원 한도 표시 | 직원 대시보드·신청서 화면과 관리자 검토 화면에 **총 지원가능 금액, 지원받은 금액, 심사 중 금액, 남은 금액**을 보여준다(3.3.4 참고). | 필수 |
| REQ-15 | 지원 범위 초과 차단 | 신청 금액이 남은 금액을 넘으면 제출을 막고 "지원 범위를 초과하여 지원할 수 없습니다"와 함께 한도·지원받은 금액·남은 금액을 안내한다. 관리자 승인 때도 다시 확인해 초과하면 승인할 수 없다. | 필수 |
| REQ-16 | 연간 지원 한도 설정 | 관리자가 직원 1인당 연간 경조사 총 지원가능 금액을 설정한다(기본 1,000,000P). 변경은 감사 로그에 남긴다. | 필수 |

#### 3.3.4 지원 한도 계산

| 구분 | 총 지원가능 금액 | 지원받은 금액 | 심사 중 금액 | 남은 금액 |
|---|---|---|---|---|
| 경조사 지원금 | 연간 한도(REQ-16), 발생일의 연도 기준 | 같은 연도 승인 건 합계 | 같은 연도 제출됨·검토중·보완요청 건 합계 | 한도 − 지원받은 금액 − 심사 중 금액 |
| 복지포인트 | 현재 포인트 잔액 | 올해 사용 승인 합계(참고용) | 제출됨·검토중·보완요청 사용 신청 합계 | 잔액 − 심사 중 금액 |

- 심사 중 금액을 빼는 이유: 여러 건을 동시에 내서 한도를 넘기는 것을 막기 위해서다.
- 임시저장은 한도 검사 없이 저장할 수 있고, 제출할 때 검사한다.

#### 3.3.3 신청 상태 흐름

```
[임시저장] ──제출──▶ [제출됨] ──검토 시작──▶ [검토중]
     ▲                  │                        │
     │                 취소                ┌─────┼──────────┐
     │                  ▼                  ▼     ▼          ▼
     │              [취소됨]           [승인]  [반려]   [보완요청]
     │                                    │                 │
     │                              포인트 지급/차감        │
     └──────────────────── 재제출 ◀───────────────────────┘
```

- 승인·반려·취소는 종료 상태라서 다시 바꿀 수 없다. 잘못 승인한 건은 관리자가 포인트 수동 조정(REQ-13)으로 바로잡는다.

---

## 4. 데이터베이스 설계 (SQLite)

```sql
-- 부서
CREATE TABLE department (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    created_at  DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- 조직원(계정)
CREATE TABLE user (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    emp_no          TEXT NOT NULL UNIQUE,          -- 사번 (로그인 ID)
    name            TEXT NOT NULL,
    department_id   INTEGER REFERENCES department(id),
    position        TEXT,                          -- 직급
    email           TEXT,
    phone           TEXT,
    hire_date       DATE,
    role            TEXT NOT NULL CHECK (role IN ('ADMIN','EMPLOYEE')),
    password_hash   TEXT NOT NULL,
    must_change_pw  INTEGER NOT NULL DEFAULT 1,
    failed_count    INTEGER NOT NULL DEFAULT 0,
    locked_until    DATETIME,
    is_active       INTEGER NOT NULL DEFAULT 1,
    pw_changed_at   DATETIME,
    created_at      DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- 경조사 기준표
CREATE TABLE event_policy (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    category        TEXT NOT NULL,                 -- 결혼/출산/조의/회갑 등
    target          TEXT NOT NULL,                 -- 본인/자녀/부모 등
    amount          INTEGER NOT NULL,
    required_docs   TEXT,                          -- 필수 증빙 안내 문구
    is_active       INTEGER NOT NULL DEFAULT 1
);

-- 신청
CREATE TABLE application (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES user(id),
    app_type        TEXT NOT NULL CHECK (app_type IN ('EVENT','WELFARE')),
    policy_id       INTEGER REFERENCES event_policy(id),  -- 경조사일 때
    welfare_item    TEXT,                                 -- 복지포인트 항목
    event_date      DATE,
    amount          INTEGER NOT NULL,
    reason          TEXT,
    status          TEXT NOT NULL DEFAULT 'DRAFT'
                    CHECK (status IN ('DRAFT','SUBMITTED','REVIEWING',
                                      'APPROVED','REJECTED','SUPPLEMENT','CANCELED')),
    reject_reason   TEXT,
    reviewer_id     INTEGER REFERENCES user(id),
    submitted_at    DATETIME,
    reviewed_at     DATETIME,
    created_at      DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- 증빙 파일
CREATE TABLE attachment (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id  INTEGER NOT NULL REFERENCES application(id),
    original_name   TEXT NOT NULL,
    stored_path     TEXT NOT NULL,                 -- UUID 파일 경로
    mime_type       TEXT,
    size_bytes      INTEGER,
    uploaded_at     DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- 포인트 원장 (잔액 = SUM(amount))
CREATE TABLE point_ledger (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES user(id),
    amount          INTEGER NOT NULL,              -- 지급 +, 차감 -
    tx_type         TEXT NOT NULL CHECK (tx_type IN
                    ('ANNUAL_GRANT','EVENT_PAY','WELFARE_USE','ADJUST')),
    application_id  INTEGER REFERENCES application(id),
    memo            TEXT,
    created_by      INTEGER REFERENCES user(id),
    created_at      DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- 알림
CREATE TABLE notification (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES user(id),
    message     TEXT NOT NULL,
    link        TEXT,
    is_read     INTEGER NOT NULL DEFAULT 0,
    created_at  DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- 운영 설정 (예: EVENT_ANNUAL_LIMIT = 연간 경조사 지원 한도)
CREATE TABLE setting (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL,
    updated_at  DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- 감사 로그
CREATE TABLE audit_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_id    INTEGER REFERENCES user(id),
    action      TEXT NOT NULL,                     -- LOGIN_OK, LOGIN_FAIL, PW_RESET, APPROVE ...
    target      TEXT,
    detail      TEXT,
    ip          TEXT,
    created_at  DATETIME DEFAULT CURRENT_TIMESTAMP
);
```

- 잔액은 따로 저장하지 않고 `point_ledger` 합계로 계산해 불일치를 막는다.
- 승인 처리(상태 변경 + 원장 기록)는 하나의 트랜잭션으로 묶는다.
- `PRAGMA foreign_keys = ON`을 연결할 때마다 켠다.

---

## 5. 화면 및 URL 구성

### 5.1 직원
| URL | 화면 |
|---|---|
| `/login` | 직원 로그인 |
| `/password/change` | 비밀번호 변경(첫 로그인 강제) |
| `/` | 대시보드: 포인트 잔액, 진행 중 신청, 알림 |
| `/apply/new` | 신청서 작성 |
| `/apply/<id>` | 신청 상세 / 보완 재제출 |
| `/my/applications` | 내 신청 내역 |
| `/my/points` | 포인트 거래 내역 |
| `/files/<attachment_id>` | 증빙 다운로드(본인 것만) |

### 5.2 관리자
| URL | 화면 |
|---|---|
| `/admin/login` | 관리자 로그인 |
| `/admin` | 대시보드: 대기 건수, 이번 달 지급액 |
| `/admin/users` | 조직원 목록·등록·수정·CSV 일괄 등록 |
| `/admin/users/<id>/reset-password` | 비밀번호 초기화(POST) |
| `/admin/departments` | 부서 관리 |
| `/admin/applications` | 신청 검토 목록 |
| `/admin/applications/<id>` | 검토 상세(승인/반려/보완요청) |
| `/admin/points` | 포인트 일괄 지급·수동 조정 |
| `/admin/policies` | 경조사 기준표·연간 지원 한도 관리 |
| `/admin/reports` | 통계·CSV 다운로드 |
| `/admin/audit` | 감사 로그 조회 |

---

## 6. 권장 프로젝트 구조

```
C:\Users\SEC\Desktop\프로젝트\
├── app.py                  # 앱 팩토리, 블루프린트 등록
├── config.py               # 설정 (SECRET_KEY는 환경변수)
├── requirements.txt
├── .env.example
├── models.py               # DB 연결, 스키마 초기화
├── auth/                   # 로그인·비밀번호·데코레이터
│   ├── routes.py
│   └── decorators.py       # @login_required, @admin_required
├── employee/               # 직원 기능
├── admin/                  # 관리자 기능
├── services/
│   ├── points.py           # 잔액 계산, 원장 기록
│   └── files.py            # 업로드 검증·저장
├── templates/
│   ├── base.html
│   ├── auth/  employee/  admin/
├── static/
├── uploads/                # .gitignore 처리
└── instance/welfare.db     # SQLite DB, .gitignore 처리
```

> 참고: 이 폴더에는 이미 할 일 관리 앱(`app.py`, `templates/`, `static/`, `todo.db`)이 있다. 개발할 때는 기존 앱을 옮기거나 하위 폴더(예: `welfare/`)에 새 앱을 만들어 파일이 겹치지 않게 한다.

**주요 패키지:** `Flask`, `Flask-WTF`(CSRF·폼), `python-dotenv`, `Werkzeug`(해시·secure_filename)

---

## 7. 비기능 요구사항

| 구분 | 요구사항 |
|---|---|
| 성능 | 직원 300명, 연간 신청 3,000건 규모에서 목록 화면 1초 이내 응답 |
| 보안 | 3.2절 SEC 항목 전부, SQL은 파라미터 바인딩만 사용, 템플릿 자동 이스케이프 유지 |
| 백업 | DB 파일과 `uploads/`를 매일 백업(스크립트 제공) |
| 호환성 | Chrome·Edge 최신 버전, 모바일 화면 너비 360px 이상 반응형 |
| 운영 | 첫 실행 때 기본 관리자 계정(`admin` / `12345`, 강제 변경)과 기본 경조사 기준표를 자동 생성 |
| 로그 | 오류는 파일 로그로 남기고, 사용자에게는 일반 오류 화면만 보여준다 |

---

## 8. 인수 조건 (테스트 시나리오)

1. 관리자가 직원을 등록하면 그 직원은 `12345`로 로그인할 수 있고, 로그인 직후 비밀번호 변경 화면으로만 이동한다.
2. 비밀번호를 `12345`나 7자 이하로 바꾸려 하면 거부된다.
3. 비밀번호를 5번 틀리면 계정이 15분 잠기고, 관리자가 잠금을 풀 수 있다.
4. 직원 계정으로 `/admin/login`에서 로그인하면 실패하고, `/admin/*` URL에 직접 접근하면 403이 나온다.
5. 직원 A는 직원 B의 신청 상세나 증빙 파일 URL에 접근할 수 없다(403).
6. `.exe` 파일이나 이름만 `.pdf`로 바꾼 파일, 10MB를 넘는 파일은 업로드가 거부된다.
7. 경조사 신청을 승인하면 원장에 지급 거래가 생기고 직원 잔액이 늘어난다.
8. 잔액보다 큰 복지포인트 사용 신청은 승인할 수 없다.
9. 반려·보완요청은 사유 없이 처리할 수 없고, 직원 화면에 사유가 보인다.
10. 위 작업들이 모두 감사 로그에 기록된다.
11. 직원 화면에 총 지원가능 금액, 지원받은 금액, 남은 금액이 보인다.
12. 남은 금액보다 큰 경조사·복지포인트 신청은 제출되지 않고 "지원 범위를 초과하여 지원할 수 없습니다" 안내가 나온다. 한도를 낮춘 뒤에는 이미 제출된 건도 초과하면 승인되지 않는다.

---

## 9. 개발 일정 (안)

| 단계 | 내용 | 기간 |
|---|---|---|
| 1단계 | 프로젝트 구조, DB 스키마, 로그인·권한·비밀번호 정책 (3.2) | 1주 |
| 2단계 | 조직원·부서 관리 (3.1) | 1주 |
| 3단계 | 신청서·증빙 업로드·검토·포인트 원장 (3.3) | 2주 |
| 4단계 | 통계, 알림, 감사 로그 화면, 테스트·보완 | 1주 |

---

## 10. 결정이 필요한 사항

- 경조사별 실제 지급 금액과 필수 증빙 목록 (3.3.1 기준표의 금액은 예시)
- 연간 경조사 총 지원가능 금액 (기본값 1,000,000P는 예시), 직급·근속별로 다르게 할지 여부
- 연간 복지포인트 기본 지급액과 미사용 포인트 이월 여부
- 이메일 알림 사용 여부와 발송 서버(SMTP) 정보
- 관리자 승인 단계를 1단계로 할지, 팀장 → 인사 2단계로 할지
- 기존 할 일 관리 앱을 같은 폴더에 둘지 여부
