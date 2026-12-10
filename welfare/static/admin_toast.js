// 관리자 화면 오른쪽 아래: 직원의 '비밀번호 초기화 요청'이 오면 팝업 알림을 띄운다.
// 30초마다 새 요청이 있는지 확인하고, [닫기]를 누른 알림은 이 탭에서 다시 띄우지 않는다.
(function () {
  "use strict";
  var box = document.getElementById("reset-toasts");
  if (!box) return;
  var FEED = box.dataset.feed, CSRF = box.dataset.csrf;
  var KEY = "resetToastClosed";
  var shown = {};

  function closed() {
    try { return JSON.parse(sessionStorage.getItem(KEY) || "[]"); } catch (e) { return []; }
  }
  function markClosed(k) {
    var list = closed();
    if (list.indexOf(k) < 0) list.push(k);
    try { sessionStorage.setItem(KEY, JSON.stringify(list.slice(-100))); } catch (e) { /* 저장 안 돼도 괜찮음 */ }
  }
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  function removeToast(t) {
    t.classList.add("leaving");
    setTimeout(function () { t.remove(); }, 200);
  }

  function makeToast(it) {
    var t = el("div", "toast");
    t.setAttribute("role", "alert");
    var head = el("div", "toast-head");
    head.appendChild(el("strong", null, "비밀번호 초기화 요청"));
    var x = el("button", "toast-x", "×");
    x.type = "button";
    x.setAttribute("aria-label", "알림 닫기");
    x.onclick = function () { markClosed(it.key); removeToast(t); };
    head.appendChild(x);
    t.appendChild(head);

    var who = [it.company, it.dept].filter(Boolean).join(" · ");
    t.appendChild(el("p", "toast-who", it.name + " (" + it.emp_no + ")"));
    if (who) t.appendChild(el("p", "toast-sub", who));
    t.appendChild(el("p", "toast-sub", "요청 " + it.at + " · 본인 확인 후 초기화해 주세요"));

    var act = el("div", "toast-actions");
    var form = el("form");
    form.method = "post";
    form.action = it.reset_url;
    form.onsubmit = function () {
      return confirm(it.name + "(" + it.emp_no + ")님의 비밀번호를 초기 비밀번호로 초기화할까요?\n본인 확인을 마쳤는지 확인하세요.");
    };
    var tok = el("input");
    tok.type = "hidden"; tok.name = "csrf_token"; tok.value = CSRF;
    form.appendChild(tok);
    var go = el("button", "btn primary small", "바로 초기화");
    go.type = "submit";
    form.appendChild(go);
    act.appendChild(form);
    var view = el("a", "btn small", "직원 정보 보기");
    view.href = it.view_url;
    act.appendChild(view);
    t.appendChild(act);
    return t;
  }

  function render(items) {
    var gone = closed(), live = {};
    items.forEach(function (it) {
      live[it.key] = true;
      if (shown[it.key] || gone.indexOf(it.key) >= 0) return;
      shown[it.key] = makeToast(it);
      box.appendChild(shown[it.key]);
    });
    // 다른 관리자가 이미 처리한 요청은 알림에서 내린다
    Object.keys(shown).forEach(function (k) {
      if (!live[k]) { removeToast(shown[k]); delete shown[k]; }
    });
  }

  function poll() {
    fetch(FEED, { credentials: "same-origin", headers: { "Accept": "application/json" } })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) { if (d && d.items) render(d.items); })
      .catch(function () { /* 잠깐 연결이 끊겨도 다음 확인 때 다시 시도 */ });
  }
  poll();
  setInterval(function () { if (!document.hidden) poll(); }, 30000);
  document.addEventListener("visibilitychange", function () { if (!document.hidden) poll(); });
})();
