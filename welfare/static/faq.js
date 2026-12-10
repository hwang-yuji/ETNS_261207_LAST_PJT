// 화면 아래 '자주 묻는 질문' 도우미. 답은 textContent로만 넣는다(HTML로 해석하지 않음).
(function () {
  var box = document.getElementById("faq-bot");
  if (!box) return;
  var form = document.getElementById("faq-form"), input = document.getElementById("faq-q");
  var out = document.getElementById("faq-answer"), chips = document.getElementById("faq-chips");
  var mode = document.getElementById("faq-mode");

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text) e.textContent = text;
    return e;
  }

  function show(data) {
    out.hidden = false;
    out.replaceChildren();
    if (!data.ok) { out.appendChild(el("p", "", data.message || "답을 가져오지 못했습니다.")); return; }
    out.appendChild(el("span", "faq-src", data.source === "ai" ? "AI 답변 · 규정표와 FAQ 기준" : data.source === "rules" ? "우리 회사 규정표에서 찾은 답" : "FAQ"));
    out.appendChild(el("p", "", data.answer));
    if (data.masked) out.appendChild(el("p", "muted small", "질문에 있던 개인정보는 가린 뒤 처리했습니다."));
    if (data.related && data.related.length) {
      var d = el("details", "faq-related");
      d.appendChild(el("summary", "", "관련 질문 " + data.related.length + "개"));
      data.related.forEach(function (r) {
        d.appendChild(el("p", "faq-rq", "Q. " + r.q));
        d.appendChild(el("p", "muted small", r.a));
      });
      out.appendChild(d);
    }
  }

  function ask(q) {
    if (!q) return;
    out.hidden = false;
    out.replaceChildren(el("p", "muted", "답을 찾는 중…"));
    fetch(box.dataset.ask, {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": box.dataset.csrf },
      body: JSON.stringify({ question: q })
    }).then(function (r) { return r.json(); })
      .then(show)
      .catch(function () { show({ ok: false }); });
  }

  form.addEventListener("submit", function (e) { e.preventDefault(); ask(input.value.trim()); });

  fetch(box.dataset.suggest, { credentials: "same-origin" })
    .then(function (r) { return r.json(); })
    .then(function (data) {
      mode.textContent = data.ai ? "AI 도우미 연결됨" : "FAQ · 규정표 답변";
      data.questions.forEach(function (q) {
        var b = el("button", "faq-chip", q);
        b.type = "button";
        b.addEventListener("click", function () { input.value = q; ask(q); });
        chips.appendChild(b);
      });
    }).catch(function () {});
})();
