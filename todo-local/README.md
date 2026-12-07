# 할 일 웹앱 (Flask + localStorage)

할 일 추가 · 완료 표시 · 삭제를 지원하는 간단한 웹앱입니다.
데이터는 서버가 아니라 **브라우저 localStorage**에 저장되므로 Vercel 같은 서버리스 환경에서도 파일 쓰기 오류(500) 없이 동작합니다.

## 내 PC에서 실행

PowerShell에서 `프로젝트` 폴더로 이동한 뒤:

```powershell
cd todo-local
```

처음 한 번만 (가상환경 만들고 Flask 설치):

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

실행:

```powershell
.\.venv\Scripts\python.exe app.py
```

브라우저에서 http://127.0.0.1:5001 을 엽니다. (5000번은 루트 폴더의 기존 앱이 쓰므로 5001번을 사용합니다.) 종료는 터미널에서 `Ctrl + C`.

## 파일 구성

- `app.py` — Flask 서버 (페이지만 제공, 데이터 저장 없음)
- `templates/index.html` — 화면
- `static/app.js` — 추가/완료/삭제 로직, localStorage 저장
- `static/style.css` — 스타일
- `vercel.json` — Vercel 배포 설정

## 참고

- 데이터는 브라우저별로 따로 저장됩니다. 다른 브라우저·기기나 시크릿 창에서는 보이지 않고, 브라우저 데이터를 지우면 함께 지워집니다.
- Vercel 배포 시 프로젝트의 Root Directory를 `todo-local`로 지정하세요.
