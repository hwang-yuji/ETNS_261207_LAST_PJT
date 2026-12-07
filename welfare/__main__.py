"""실행: 프로젝트 폴더에서  .\\.venv\\Scripts\\python.exe -m welfare"""
import os

from . import create_app

app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 5001)),
            debug=os.environ.get("FLASK_DEBUG") == "1")
