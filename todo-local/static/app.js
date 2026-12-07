// 할 일 데이터는 서버 API(/api/todos)를 통해 Supabase 데이터베이스에 저장합니다.
const form = document.getElementById("todo-form");
const input = document.getElementById("todo-input");
const list = document.getElementById("todo-list");
const summary = document.getElementById("summary");
const empty = document.getElementById("empty");
const errorBox = document.getElementById("error");

let todos = [];

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(data.error || "요청에 실패했습니다.");
  }
  return res.status === 204 ? null : res.json();
}

function showError(message) {
  errorBox.textContent = message;
  errorBox.hidden = !message;
}

// 요청을 실행하고, 실패하면 메시지를 보여 줍니다.
async function run(action) {
  try {
    showError("");
    await action();
  } catch (e) {
    showError(e.message);
  }
  render();
}

function render() {
  list.innerHTML = "";

  for (const todo of todos) {
    const li = document.createElement("li");
    li.className = "todo-item" + (todo.done ? " done" : "");

    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.checked = todo.done;
    checkbox.setAttribute("aria-label", "완료 표시");
    checkbox.addEventListener("change", () => toggleTodo(todo));

    const text = document.createElement("span");
    text.className = "todo-text";
    text.textContent = todo.text; // textContent로 넣어 HTML 삽입 방지

    const del = document.createElement("button");
    del.className = "delete";
    del.textContent = "삭제";
    del.addEventListener("click", () => deleteTodo(todo.id));

    li.append(checkbox, text, del);
    list.appendChild(li);
  }

  const doneCount = todos.filter((t) => t.done).length;
  summary.textContent = todos.length ? `전체 ${todos.length}개 · 완료 ${doneCount}개` : "";
  empty.hidden = todos.length > 0;
}

const loadTodos = () =>
  run(async () => {
    todos = await api("/api/todos");
  });

const addTodo = (text) =>
  run(async () => {
    const todo = await api("/api/todos", { method: "POST", body: JSON.stringify({ text }) });
    todos.unshift(todo);
  });

const toggleTodo = (todo) =>
  run(async () => {
    const updated = await api(`/api/todos/${todo.id}`, {
      method: "PATCH",
      body: JSON.stringify({ done: !todo.done }),
    });
    todos = todos.map((t) => (t.id === updated.id ? updated : t));
  });

const deleteTodo = (id) =>
  run(async () => {
    await api(`/api/todos/${id}`, { method: "DELETE" });
    todos = todos.filter((t) => t.id !== id);
  });

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = input.value.trim();
  if (!text) return;
  input.value = "";
  await addTodo(text);
  input.focus();
});

loadTodos();
