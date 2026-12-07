# 할 일 관리 앱 (Flask)

## 실행

```powershell
.\.venv\Scripts\python.exe app.py
```

브라우저에서 http://127.0.0.1:5000 을 엽니다.

## 처음 설치할 때 (가상환경이 없을 때)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## 기능

- 할 일 추가 (우선순위, 마감일)
- 완료 체크 / 해제, 수정, 삭제
- 전체 · 진행 중 · 완료 필터, 검색
- 진행률 표시, 마감일 지난 항목 강조
- 완료된 항목 한 번에 삭제
- 데이터는 `todo.db` (SQLite)에 저장
