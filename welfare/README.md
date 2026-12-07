# 경조사·복지포인트 관리 시스템

Flask + SQLite로 만든 사내 경조사 지원금·복지포인트 신청 시스템입니다. 요구사항은 [../PRD_경조사_복지포인트.md](../PRD_경조사_복지포인트.md)를 따릅니다.
같은 폴더의 할 일 관리 앱과 겹치지 않도록 `welfare/` 폴더에 따로 두었습니다.

## 실행

프로젝트 폴더(`C:\Users\SEC\Desktop\프로젝트`)에서:

```powershell
.\.venv\Scripts\python.exe -m welfare
```

- 직원: http://127.0.0.1:5001/login
- 관리자: http://127.0.0.1:5001/admin/login

처음 실행하면 `welfare/instance/welfare.db`가 만들어지고 다음 값이 들어갑니다.

- 관리자 계정 `admin` / 초기 비밀번호 `12345` (첫 로그인 때 변경)
- 기본 부서 4개, 경조사 기준표 6개, 연간 경조사 총 지원가능 금액 1,000,000P (모두 예시값이니 관리자 화면에서 바꾸세요)

## 지원 한도 (총 지원가능 금액 / 지원받은 금액 / 남은 금액)

| 구분 | 총 지원가능 금액 | 남은 금액 |
|---|---|---|
| 경조사 지원금 | 직원 1인당 연간 한도 (관리자 > 경조사 기준에서 설정) | 한도 − 올해 지원받은 금액 − 심사 중 금액 |
| 복지포인트 | 현재 포인트 잔액 | 잔액 − 심사 중인 사용 신청 금액 |

- 직원 대시보드와 신청서에 총 지원가능 금액, 지원받은 금액, 심사 중 금액, 남은 금액이 표시됩니다.
- 신청 금액이 남은 금액을 넘으면 신청서에서 바로 경고가 뜨고 제출 버튼이 막힙니다. 서버에서도 다시 검사해 "지원 범위를 초과하여 지원할 수 없습니다"와 남은 금액을 안내합니다.
- 관리자가 한도를 낮춘 뒤에는, 이미 제출된 건이라도 승인하면 한도를 넘는 경우 승인 버튼이 막히고 같은 안내가 나옵니다.
- 경조사 한도는 경조사 발생일의 연도 기준입니다. 임시저장은 한도와 관계없이 됩니다.

## 테스트 (PRD 8장 인수 조건 1~12 포함 25개)

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s welfare/tests -t .
```

## 백업

```powershell
.\.venv\Scripts\python.exe -m welfare.backup
```

`welfare/backups/<날짜_시각>/`에 DB와 증빙 파일을 복사하고 30일 넘은 백업은 지웁니다. Windows 작업 스케줄러에 매일 1회 등록해 쓰세요.

## 운영 메모

- **비밀키**: 환경변수 `WELFARE_SECRET_KEY`가 있으면 그 값을 쓰고, 없으면 `instance/secret_key`를 자동 생성해 씁니다. 코드에는 비밀키가 없습니다.
- **저장소에 올리지 않는 것**: `instance/`(DB·비밀키·로그), `uploads/`(증빙), `backups/`.
- **증빙 파일**: `uploads/<연도>/<신청번호>/<UUID>.<확장자>`로 저장됩니다. 웹에서 바로 열리지 않고 `/files/<id>`에서 권한(본인 또는 관리자)을 확인한 뒤에만 내려갑니다.
- **포트**: 기본 5001. 바꾸려면 `$env:PORT = "8080"` 후 실행.
- 개발 서버(Flask 내장)이므로 사내 운영 시에는 `waitress` 같은 WSGI 서버로 띄우고 HTTPS 뒤에 두세요. HTTPS를 쓰면 `SESSION_COOKIE_SECURE = True`도 켜야 합니다.

## 온라인 배포 (GitHub · Vercel · Supabase)

| 구성 | 내용 |
|---|---|
| GitHub | `hwang-yuji/ETNS_261207_LAST_PJT` 저장소 (Vercel과 연결: `main` 푸시 → 운영 배포, 다른 브랜치 → 미리보기 배포) |
| Vercel | 프로젝트 `etns-welfare` (주소: etns-welfare.vercel.app, etns-261207-lastpjt.vercel.app). 진입점 `api/index.py`, 설정 `vercel.json`, 의존성 `requirements.txt` (모두 저장소 최상위) |
| Supabase | 프로젝트 `261207_ETNS_DB`. DB 스키마 `supabase/migrations/`, 증빙 파일은 비공개 Storage 버킷 `welfare-evidence` |

Vercel 환경변수 (값은 로컬 `.env.supabase`에만 있고 저장소에는 올리지 않습니다):

| 이름 | 용도 |
|---|---|
| `DATABASE_URL` | Supabase 연결 풀러(트랜잭션 모드, 6543) 주소 |
| `SUPABASE_URL`, `SUPABASE_SECRET_KEY` | 증빙 파일 Storage |
| `WELFARE_SECRET_KEY` | 세션 서명 키 |
| `WELFARE_INITIAL_ADMIN_PASSWORD` | DB에 관리자가 없을 때 만드는 `admin` 계정의 초기 비밀번호 |

스키마를 바꿀 때는 `supabase/migrations/`에 SQL을 추가하고 프로젝트 폴더에서:

```powershell
supabase db push --remote
```

CLI로 바로 운영 배포하려면 프로젝트 폴더에서:

```powershell
vercel deploy --prod
```

## PRD와 다르게 구현한 부분

| PRD | 구현 | 이유 |
|---|---|---|
| CSRF: Flask-WTF | 세션 토큰 방식으로 직접 구현 (`security.py`) | 추가 패키지 없이 Flask만으로 동작 |
| 비밀키: python-dotenv | 환경변수 또는 자동 생성 파일 | 위와 같음 |
| 폴더 구조: 루트에 `app.py` | `welfare/` 패키지 | 같은 폴더의 기존 할 일 앱과 분리 (PRD 6장 참고) |
| 이메일 알림 | 미구현 (화면 알림만) | PRD에서 선택 사항, SMTP 정보 미정 |

## 구조

```
welfare/
├── __init__.py     앱 생성, 오류 화면, 템플릿 도우미
├── __main__.py     실행 진입점
├── config.py       설정값 (업로드 한도, 잠금 횟수, 신청 기한, 기본 지원 한도)
├── db.py           스키마, 초기 데이터
├── security.py     로그인 상태, 권한, CSRF, 비밀번호 정책, 감사 로그
├── services.py     포인트 원장, 지원 한도 계산, 증빙 파일 검증·저장, 알림
├── auth.py         직원/관리자 로그인, 비밀번호 변경
├── employee.py     대시보드, 신청·수정·취소, 내역, 증빙 다운로드
├── admin.py        조직원·부서·신청 검토·포인트·기준표·한도·통계·감사 로그
├── backup.py       백업 스크립트
├── templates/      화면
├── static/         스타일
└── tests/          인수 테스트
```
