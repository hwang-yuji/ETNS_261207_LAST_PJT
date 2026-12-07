import sqlite3
from datetime import date
from pathlib import Path

from flask import Flask, g, redirect, render_template, request, url_for, flash, abort

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "todo.db"

app = Flask(__name__)
app.config["SECRET_KEY"] = "change-me-in-production"

PRIORITIES = {"high": "높음", "medium": "보통", "low": "낮음"}


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    with sqlite3.connect(DB_PATH) as db:
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS todos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                priority TEXT NOT NULL DEFAULT 'medium',
                due_date TEXT,
                done INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
            )
            """
        )


def get_todo(todo_id):
    todo = get_db().execute("SELECT * FROM todos WHERE id = ?", (todo_id,)).fetchone()
    if todo is None:
        abort(404)
    return todo


def read_form():
    title = request.form.get("title", "").strip()
    priority = request.form.get("priority", "medium")
    if priority not in PRIORITIES:
        priority = "medium"
    due_date = request.form.get("due_date") or None
    return title, priority, due_date


@app.route("/")
def index():
    status = request.args.get("status", "all")
    q = request.args.get("q", "").strip()

    sql = "SELECT * FROM todos WHERE 1=1"
    params = []
    if status == "active":
        sql += " AND done = 0"
    elif status == "done":
        sql += " AND done = 1"
    if q:
        sql += " AND title LIKE ?"
        params.append(f"%{q}%")
    sql += """
        ORDER BY done ASC,
                 CASE priority WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END,
                 due_date IS NULL, due_date ASC,
                 id DESC
    """
    todos = get_db().execute(sql, params).fetchall()

    counts = get_db().execute(
        "SELECT COUNT(*) AS total, COALESCE(SUM(done), 0) AS done FROM todos"
    ).fetchone()

    return render_template(
        "index.html",
        todos=todos,
        status=status,
        q=q,
        total=counts["total"],
        done_count=counts["done"],
        priorities=PRIORITIES,
        today=date.today().isoformat(),
    )


@app.post("/add")
def add():
    title, priority, due_date = read_form()
    if not title:
        flash("할 일 내용을 입력해 주세요.")
    else:
        db = get_db()
        db.execute(
            "INSERT INTO todos (title, priority, due_date) VALUES (?, ?, ?)",
            (title, priority, due_date),
        )
        db.commit()
    return redirect(url_for("index"))


@app.post("/toggle/<int:todo_id>")
def toggle(todo_id):
    get_todo(todo_id)
    db = get_db()
    db.execute("UPDATE todos SET done = 1 - done WHERE id = ?", (todo_id,))
    db.commit()
    return redirect(request.referrer or url_for("index"))


@app.route("/edit/<int:todo_id>", methods=["GET", "POST"])
def edit(todo_id):
    todo = get_todo(todo_id)
    if request.method == "POST":
        title, priority, due_date = read_form()
        if not title:
            flash("할 일 내용을 입력해 주세요.")
            return redirect(url_for("edit", todo_id=todo_id))
        db = get_db()
        db.execute(
            "UPDATE todos SET title = ?, priority = ?, due_date = ? WHERE id = ?",
            (title, priority, due_date, todo_id),
        )
        db.commit()
        return redirect(url_for("index"))
    return render_template("edit.html", todo=todo, priorities=PRIORITIES)


@app.post("/delete/<int:todo_id>")
def delete(todo_id):
    get_todo(todo_id)
    db = get_db()
    db.execute("DELETE FROM todos WHERE id = ?", (todo_id,))
    db.commit()
    return redirect(request.referrer or url_for("index"))


@app.post("/clear-done")
def clear_done():
    db = get_db()
    db.execute("DELETE FROM todos WHERE done = 1")
    db.commit()
    return redirect(url_for("index"))


init_db()

if __name__ == "__main__":
    app.run(debug=True, port=5000)
