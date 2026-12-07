"""할 일 웹앱 (Flask + 브라우저 localStorage)

서버는 화면(HTML/CSS/JS)만 내려주고, 할 일 데이터는 저장하지 않습니다.
데이터는 각 사용자의 브라우저 localStorage에 저장되므로
파일 쓰기가 불가능한 Vercel 같은 서버리스 환경에서도 그대로 동작합니다.
"""

from flask import Flask, render_template

app = Flask(__name__)


@app.route("/")
def index():
    return render_template("index.html")


if __name__ == "__main__":
    # 5000번은 루트 폴더의 기존 할 일 앱이 쓰므로 5001번을 사용합니다.
    app.run(debug=True, port=5001)
