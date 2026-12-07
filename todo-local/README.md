# 할 일 웹앱 (Flask + Supabase)

할 일 추가 · 완료 표시 · 삭제를 지원하는 간단한 웹앱입니다.
데이터는 **Supabase(PostgreSQL)** 의 `todos` 테이블에 저장되며, 사이트 방문자 모두가 같은 목록을 함께 봅니다.

- 배포 주소: https://etns-261207-pm-five.vercel.app
- Supabase 프로젝트: `261207_ETNS_DB` (서울 리전)

## 구조

브라우저 → Flask API(`/api/todos`) → Supabase REST API

Supabase secret 키는 서버 환경변수에만 있고 브라우저에는 노출되지 않습니다.
`todos` 테이블은 RLS가 켜져 있고 정책이 없어서, 공개 키(anon/publishable)로는 직접 접근할 수 없습니다.

## 환경변수

| 이름 | 설명 |
| --- | --- |
| `SUPABASE_URL` | `https://<project-ref>.supabase.co` |
| `SUPABASE_SECRET_KEY` | Supabase secret 키 (`sb_secret_...`) |

- Vercel: Production 환경변수로 등록되어 있습니다.
- 내 PC: `todo-local/.env.supabase` 파일에 넣어 두면 `app.py`가 자동으로 읽습니다. (Git에는 올라가지 않습니다.)

## 내 PC에서 실행

```powershell
cd todo-local
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

브라우저에서 http://127.0.0.1:5001 을 엽니다. 내 PC에서 실행해도 같은 Supabase DB를 사용합니다.

## 데이터베이스 변경 (Supabase CLI)

테이블 정의는 `supabase/migrations/`에 있습니다. 새 마이그레이션을 만들고 올리려면:

```powershell
supabase migration new <이름>
supabase db push --remote
```

## 배포 (Vercel CLI)

```powershell
vercel deploy --prod
```

## 파일 구성

- `app.py` — Flask 서버 (페이지 + `/api/todos` API)
- `templates/index.html` — 화면
- `static/app.js` — 추가/완료/삭제 로직 (API 호출)
- `static/style.css` — 스타일
- `supabase/` — Supabase CLI 설정과 마이그레이션
- `vercel.json`, `.vercelignore` — Vercel 배포 설정
