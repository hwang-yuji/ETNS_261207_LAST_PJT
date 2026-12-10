import io
from datetime import date

from flask import (Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template, request,
                   send_file, url_for)

from . import eligibility as E
from . import family as F
from . import ocr as O
from . import guide as G
from . import regulations as R
from . import storage
from . import services as S
from .db import get_db, now_str
from .security import audit, employee_required, login_required

bp = Blueprint("employee", __name__)


# ---------------------------------------------------------------- 대시보드
@bp.route("/")
@employee_required
def dashboard():
    db = get_db()
    uid = g.user["id"]
    year = str(date.today().year)
    ongoing = db.execute(
        S.APP_SELECT + " WHERE a.user_id=? AND a.status IN ('DRAFT','SUBMITTED','REVIEWING','SUPPLEMENT')"
                       " ORDER BY a.id DESC", (uid,)).fetchall()
    notes = db.execute("SELECT * FROM notification WHERE user_id=? ORDER BY id DESC LIMIT 10",
                       (uid,)).fetchall()
    counts = db.execute(
        """SELECT COUNT(CASE WHEN status='APPROVED' AND substr(event_date,1,4)=? THEN 1 END) AS approved,
                  COUNT(CASE WHEN status IN ('SUBMITTED','REVIEWING','SUPPLEMENT') THEN 1 END) AS ongoing
           FROM application WHERE user_id=? AND app_type='EVENT'""", (year, uid)).fetchone()
    return render_template("employee/dashboard.html", ongoing=ongoing, notes=notes, counts=counts,
                           event_usage=S.event_usage(db, uid, date.today().year))


@bp.post("/notifications/read")
@login_required
def notifications_read():
    db = get_db()
    db.execute("UPDATE notification SET is_read=1 WHERE user_id=?", (g.user["id"],))
    db.commit()
    return redirect(request.referrer or url_for("employee.dashboard"))


# ---------------------------------------------------------------- 신청서 작성/수정
def _form_page(form, app_row=None, attachments=(), status=200):
    db = get_db()
    all_rules = R.active_rules(db, g.user["company_id"])
    kind = form.get("benefit_type") or ""
    if not kind and form.get("policy_id"):
        kind = next((r["benefit_type"] for r in all_rules if r["id"] == form["policy_id"]), "")
    policies = [r for r in all_rules if r["benefit_type"] == kind] if kind else all_rules
    form = dict(form, benefit_type=kind)
    exclude = app_row["id"] if app_row else 0
    ev = S.parse_date(form.get("event_date"))
    selected = form.get("beneficiary") or (
        "self" if form.get("beneficiary_relation") == "SELF" else str(form.get("beneficiary_id") or ""))
    return render_template(
        "employee/apply_form.html", form=form, app=app_row, attachments=attachments,
        policies=policies, benefit_desc=R.BENEFIT_DESC.get(kind, ""),
        other_types=[t for t, _, _ in R.by_type(all_rules) if t != kind], regulation_doc=R.current_doc(db, g.user["company_id"]),
        version_info=R.version_info(db, g.user["company_id"], g.user["company_name"]),
        example_items=R.examples(policies),
        family=F.members_of(db, g.user["id"]), selected_beneficiary=selected,
        selected_partner=form.get("partner") or str(form.get("partner_id") or ""),
        event_usage=S.event_usage(db, g.user["id"], (ev or date.today()).year, exclude),
        deadline_days=current_app.config["EVENT_DEADLINE_DAYS"],
        max_files=current_app.config["MAX_FILES_PER_APP"],
        self_checks=[G.fill(item["check"], deadline=current_app.config["EVENT_DEADLINE_DAYS"]) for item in G.GUIDE],
    ), status


def _save_application(app_row=None):
    """신청서 저장. 성공하면 redirect, 실패하면 폼을 다시 그린다."""
    db = get_db()
    cfg = current_app.config
    uid = g.user["id"]
    f = request.form
    submit = f.get("action") == "submit"
    today = date.today()

    # 복리후생 신청은 모두 회사 규정표 항목(event_policy)으로 한다 (예전 복지포인트 신청은 없앴음)
    form = {
        "app_type": "EVENT",
        "benefit_type": f.get("benefit_type", "").strip(),
        "policy_id": S.parse_int(f.get("policy_id")),
        "welfare_item": None,
        "event_date": f.get("event_date") or None,
        "amount": 0,
        "reason": f.get("reason", "").strip()[:1000],
        "beneficiary": f.get("beneficiary", "").strip(),
        "beneficiary_id": None,
        "beneficiary_relation": None,
        "partner": f.get("partner", "").strip(),
        "partner_id": None,
    }
    # 사유 칸에 적은 주민등록번호·전화번호는 저장하기 전에 가린다
    form["reason"], masked = G.mask_personal(form["reason"])
    if masked:
        flash("사유·내용에 적힌 주민등록번호·전화번호는 개인정보 보호를 위해 가려서 저장했습니다.", "info")
    errors = []
    ev = S.parse_date(form["event_date"])
    if form["event_date"] and ev is None:
        errors.append("날짜 형식이 올바르지 않습니다.")

    # 경조 대상자: 본인 또는 등록된 가족 (이름을 직접 적지 않는다)
    if form["beneficiary"] == "self":
        form["beneficiary_relation"] = "SELF"
    elif form["beneficiary"]:
        member = db.execute("SELECT * FROM family_member WHERE id=? AND user_id=? AND is_active=1",
                            (S.parse_int(form["beneficiary"], 0), uid)).fetchone()
        if member is None:
            errors.append("지원 대상자를 다시 골라 주세요.")
        else:
            form["beneficiary_id"], form["beneficiary_relation"] = member["id"], member["relation"]
    elif submit:
        errors.append("지원 대상자를 골라 주세요. 목록에 없는 가족은 인사 담당자에게 등록을 요청하세요.")
    if form["partner"]:
        partner = db.execute(
            "SELECT id FROM family_member WHERE id=? AND user_id=? AND relation='SPOUSE' AND is_active=1",
            (S.parse_int(form["partner"], 0), uid)).fetchone()
        if partner is None:
            errors.append("혼인 상대(배우자)를 다시 골라 주세요.")
        else:
            form["partner_id"] = partner["id"]

    policy = None
    if form["app_type"] == "EVENT":
        if form["policy_id"]:
            policy = db.execute("SELECT * FROM event_policy WHERE id=? AND is_active=1 AND company_id=?",
                                (form["policy_id"], g.user["company_id"])).fetchone()
        if policy is None:
            errors.append("지원 항목을 선택해 주세요.")
        elif policy["amount_mode"] == "ACTUAL":
            # 실비: 직원이 실제 쓴 금액을 적고, 규정표 금액이 1회 한도
            form["amount"] = S.parse_int(f.get("amount"), 0)
            if form["amount"] <= 0 and submit:
                errors.append("실제 사용한 금액(신청 금액)을 입력해 주세요.")
            elif form["amount"] < 0:
                form["amount"] = 0
            elif form["amount"] > policy["amount"]:
                errors.append(f"'{policy['category']}'은(는) 1회 {policy['amount']:,}원까지 지원합니다. "
                              f"신청 금액을 {policy['amount']:,}원 이하로 입력해 주세요.")
        else:
            form["amount"] = policy["amount"]
        if policy is not None:
            form["benefit_type"] = policy["benefit_type"]
        if ev is None and not form["event_date"]:
            errors.append("발생일(사용·납입일)을 입력해 주세요.")
        elif ev is not None and (today - ev).days > cfg["EVENT_DEADLINE_DAYS"]:
            errors.append(f"발생일(사용·납입일)로부터 {cfg['EVENT_DEADLINE_DAYS']}일이 지나 신청할 수 없습니다.")
        if policy is not None and ev is not None:
            dup = db.execute(
                """SELECT id FROM application WHERE user_id=? AND policy_id=? AND event_date=?
                   AND status NOT IN ('REJECTED','CANCELED') AND id != ?""",
                (uid, policy["id"], ev.isoformat(), app_row["id"] if app_row else 0)).fetchone()
            if dup:
                errors.append(f"같은 항목·같은 날짜의 신청이 이미 있습니다. (신청번호 {dup['id']})")
            elif submit:
                usage = S.event_usage(db, uid, ev.year, app_row["id"] if app_row else 0)
                if form["amount"] > usage["remaining"]:
                    errors.append(S.over_limit_message(usage, form["amount"]))

    # 규정 점검: 지원 대상 관계·근속·중복 (제출할 때만 막는다. 임시 저장은 된다)
    if form["app_type"] == "EVENT" and policy is not None and form["beneficiary_relation"]:
        if not E.needs_partner(policy, form["beneficiary_relation"]):
            form["partner_id"] = None
        if submit:
            results = E.check(db, g.user, policy, form["beneficiary_relation"], form["beneficiary_id"],
                              form["partner_id"], ev, app_row["id"] if app_row else 0)
            for r in E.blocked(results):
                errors.append(r["detail"] + (f" (근거: {r['article']})" if r["article"] else ""))

    new_files, file_errors = S.read_uploads(request.files.getlist("files"))
    errors += file_errors
    # OCR 자동 판독: 주민번호 뒷자리가 보이는 파일은 저장하지 않는다
    flagged = []
    for it in list(new_files):
        result = O.scan(it)
        if result is None:
            continue
        if result.rrn_unmasked:
            new_files.remove(it)
            flagged.append((it, result))
        else:
            it["ocr"] = "CLEAN"
    existing = S.live_attachments(db, app_row["id"] if app_row else 0)
    if len(existing) + len(new_files) > cfg["MAX_FILES_PER_APP"]:
        errors.append(f"증빙 파일은 신청 1건당 {cfg['MAX_FILES_PER_APP']}개까지 올릴 수 있습니다.")
    if submit and not file_errors and not flagged and len(existing) + len(new_files) == 0:
        errors.append("증빙 서류를 1개 이상 첨부해 주세요.")

    if errors:
        if flagged:
            errors.append("주민등록번호 뒷자리가 보이는 파일(" + ", ".join(it["name"] for it, _ in flagged)
                          + ")은 저장하지 않았습니다. 뒷자리를 가린 서류로 다시 올려 주세요.")
        for e in errors:
            flash(e, "error")
        return _form_page(form, app_row, existing, status=400)

    auto_return = bool(flagged) and submit
    if auto_return:
        # 자동 반송: 담당자에게 넘기지 않고 바로 보완 요청 상태로
        status, submitted_at = "SUPPLEMENT", now_str()
    elif submit:
        status, submitted_at = "SUBMITTED", now_str()
    else:
        status = app_row["status"] if app_row else "DRAFT"
        submitted_at = app_row["submitted_at"] if app_row else None

    values = (form["app_type"], form["policy_id"], form["welfare_item"],
              ev.isoformat() if ev else None, form["amount"], form["reason"], status, submitted_at,
              form["beneficiary_id"], form["beneficiary_relation"], form["partner_id"])
    if app_row is None:
        cur = db.execute(
            """INSERT INTO application (app_type, policy_id, welfare_item, event_date, amount, reason,
                                        status, submitted_at, beneficiary_id, beneficiary_relation, partner_id,
                                        user_id)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (*values, uid))
        app_id = cur.lastrowid
    else:
        app_id = app_row["id"]
        db.execute(
            """UPDATE application SET app_type=?, policy_id=?, welfare_item=?, event_date=?, amount=?,
                      reason=?, status=?, submitted_at=?, beneficiary_id=?, beneficiary_relation=?,
                      partner_id=? WHERE id=?""", (*values, app_id))
    S.save_uploads(db, app_id, new_files)
    if flagged:
        names = ", ".join(it["name"] for it, _ in flagged)
        for it, result in flagged:
            S.save_returned(db, app_id, it["name"], RRN_RETURN_REASON, result.masked_preview, result.preview_mime)
        audit("APP_AUTO_RETURN" if auto_return else "FILE_AUTO_REFUSE", f"application:{app_id}", names, commit=False)

    if auto_return:
        reason = f"[자동 반송] {names}: {RRN_RETURN_REASON}"
        db.execute("UPDATE application SET reject_reason=?, reviewed_at=?, reviewer_id=NULL WHERE id=?",
                   (reason, now_str(), app_id))
        S.notify(db, uid, reason, url_for("employee.application_detail", app_id=app_id))
        flash(reason, "error")
    elif flagged:
        flash(f"{names}: {RRN_RETURN_REASON}", "error")
        flash("임시 저장했습니다.", "success")
    elif submit:
        resubmit = app_row is not None and app_row["status"] == "SUPPLEMENT"
        S.notify_admins(db, f"{g.user['name']}님의 신청 {'재제출' if resubmit else '접수'} (신청번호 {app_id})",
                        url_for("admin.application_detail", app_id=app_id))
        audit("APP_RESUBMIT" if resubmit else "APP_SUBMIT", f"application:{app_id}", commit=False)
        label = S.submit_label(policy) if policy is not None else "복리후생"
        flash(f"{label} 신청{' 재제출' if resubmit else ''} 접수가 완료되었습니다. (신청번호 {app_id}) "
              "담당자 검토 후 결과를 알려드립니다.", "success")
    else:
        flash("임시 저장했습니다.", "success")
    db.commit()
    return redirect(url_for("employee.application_detail", app_id=app_id))


RRN_RETURN_REASON = ("서류에서 가려지지 않은 주민등록번호 뒷자리가 확인되어 파일을 저장하지 않았습니다. "
                     "뒷자리를 가린 서류로 다시 올려 주세요.")


@bp.get("/apply/check")
@employee_required
def apply_check():
    """신청서를 쓰는 동안 규정 점검 결과를 미리 보여준다 (저장하지 않음, 최종 판단은 제출할 때 서버가 한다)."""
    db = get_db()
    uid = g.user["id"]
    a = request.args
    policy = db.execute("SELECT * FROM event_policy WHERE id=? AND is_active=1 AND company_id=?",
                        (S.parse_int(a.get("policy_id"), 0), g.user["company_id"])).fetchone()
    if policy is None:
        return jsonify(results=[], blocked=False, needs_partner=False)
    relation, member_id = None, None
    if a.get("beneficiary") == "self":
        relation = "SELF"
    elif a.get("beneficiary"):
        m = db.execute("SELECT id, relation FROM family_member WHERE id=? AND user_id=? AND is_active=1",
                       (S.parse_int(a.get("beneficiary"), 0), uid)).fetchone()
        if m:
            relation, member_id = m["relation"], m["id"]
    if relation is None:
        return jsonify(results=[], blocked=False, needs_partner=False)
    partner = db.execute("SELECT id FROM family_member WHERE id=? AND user_id=? AND relation='SPOUSE' AND is_active=1",
                         (S.parse_int(a.get("partner"), 0), uid)).fetchone()
    results = E.check(db, g.user, policy, relation, member_id, partner["id"] if partner else None,
                      S.parse_date(a.get("event_date")), S.parse_int(a.get("app_id"), 0))
    return jsonify(results=results, blocked=bool(E.blocked(results)),
                   needs_partner=E.needs_partner(policy, relation))


@bp.route("/apply/new", methods=["GET", "POST"])
@employee_required
def apply_new():
    if request.method == "POST":
        return _save_application()
    kind = request.args.get("type", "").strip()
    if not kind:
        rules = R.active_rules(get_db(), g.user["company_id"])
        return render_template("employee/apply_choose.html", groups=R.by_type(rules))
    return _form_page({"app_type": "EVENT", "benefit_type": kind})


def _own_application(app_id):
    row = get_db().execute(S.APP_SELECT + " WHERE a.id=?", (app_id,)).fetchone()
    if row is None:
        abort(404)
    if row["user_id"] != g.user["id"]:
        abort(403)
    return row


@bp.route("/apply/<int:app_id>")
@employee_required
def application_detail(app_id):
    row = _own_application(app_id)
    db = get_db()
    attachments = db.execute("SELECT * FROM attachment WHERE application_id=? ORDER BY id",
                             (app_id,)).fetchall()
    db.execute("UPDATE notification SET is_read=1 WHERE user_id=? AND link=?",
               (g.user["id"], url_for("employee.application_detail", app_id=app_id)))
    db.commit()
    return render_template("employee/application_detail.html", app=row, attachments=attachments,
                           returned=S.returned_files(db, app_id), editable=row["status"] in S.EDITABLE_STATUSES)


@bp.route("/apply/<int:app_id>/edit", methods=["GET", "POST"])
@employee_required
def application_edit(app_id):
    row = _own_application(app_id)
    if row["status"] not in S.EDITABLE_STATUSES:
        flash("임시 저장 또는 보완 요청 상태에서만 수정할 수 있습니다.", "error")
        return redirect(url_for("employee.application_detail", app_id=app_id))
    if row["app_type"] != "EVENT":
        flash("예전 복지포인트 신청은 더 이상 수정할 수 없습니다. 취소 후 복리후생 신청으로 다시 신청해 주세요.", "error")
        return redirect(url_for("employee.application_detail", app_id=app_id))
    if request.method == "POST":
        return _save_application(row)
    attachments = get_db().execute("SELECT * FROM attachment WHERE application_id=? ORDER BY id",
                                   (app_id,)).fetchall()
    return _form_page(dict(row), row, attachments)


@bp.post("/apply/<int:app_id>/cancel")
@employee_required
def application_cancel(app_id):
    row = _own_application(app_id)
    if row["status"] not in ("DRAFT", "SUBMITTED"):
        flash("임시 저장 또는 제출됨 상태에서만 취소할 수 있습니다.", "error")
    else:
        db = get_db()
        cur = db.execute("UPDATE application SET status='CANCELED' WHERE id=? AND status IN ('DRAFT','SUBMITTED')",
                         (app_id,))
        if cur.rowcount == 1:
            S.purge_attachments(db, app_id)          # 취소하면 증빙 원본도 바로 지운다
        audit("APP_CANCEL", f"application:{app_id}")
        flash("신청을 취소했습니다.", "success")
    return redirect(url_for("employee.application_detail", app_id=app_id))


@bp.post("/apply/<int:app_id>/files/<int:att_id>/delete")
@employee_required
def attachment_delete(app_id, att_id):
    row = _own_application(app_id)
    if row["status"] not in S.EDITABLE_STATUSES:
        abort(403)
    db = get_db()
    att = db.execute("SELECT * FROM attachment WHERE id=? AND application_id=?", (att_id, app_id)).fetchone()
    if att is None:
        abort(404)
    S.delete_attachment_file(att)
    db.execute("DELETE FROM attachment WHERE id=?", (att_id,))
    db.commit()
    flash("첨부 파일을 삭제했습니다.", "success")
    return redirect(url_for("employee.application_edit", app_id=app_id))


# ---------------------------------------------------------------- 내역
@bp.route("/guide")
@employee_required
def guide():
    """신청 전 자가 점검: 주요 반송·반려 사유 Q&A."""
    days = current_app.config["EVENT_DEADLINE_DAYS"]
    items = [dict(g_, a=G.fill(g_["a"], deadline=days), check=G.fill(g_["check"], deadline=days))
             for g_ in G.GUIDE]
    return render_template("employee/guide.html", items=items, privacy=G.PRIVACY_QA)


@bp.route("/my/applications")
@employee_required
def my_applications():
    db = get_db()
    tab = request.args.get("tab", "")
    if tab not in MY_TABS:
        tab = ""
    sql = S.APP_SELECT + " WHERE a.user_id=?"
    params = [g.user["id"]]
    if tab:
        statuses = MY_TABS[tab][1]
        sql += f" AND a.status IN ({','.join('?' * len(statuses))})"
        params += statuses
    sql += " ORDER BY a.id DESC"
    rows, pager = S.paginate(db, sql, params)

    by_status = {r["status"]: r["n"] for r in db.execute(
        "SELECT status, COUNT(*) AS n FROM application WHERE user_id=? GROUP BY status", (g.user["id"],))}
    counts = {"": sum(by_status.values())}
    for key, (_, statuses) in MY_TABS.items():
        counts[key] = sum(by_status.get(st, 0) for st in statuses)
    returned = {}
    ids = [r["id"] for r in rows if r["status"] in ("SUPPLEMENT", "REJECTED")]
    if ids:
        for rf in db.execute(f"SELECT * FROM returned_file WHERE application_id IN ({','.join('?' * len(ids))})"
                             " ORDER BY id", ids):
            returned.setdefault(rf["application_id"], []).append(rf)
    return render_template("employee/applications.html", rows=rows, pager=pager, tab=tab, returned=returned,
                           tabs=[("", "전체")] + [(k, v[0]) for k, v in MY_TABS.items()], counts=counts)


# 내 신청 목록의 탭: 키 → (이름, 포함하는 상태)
MY_TABS = {
    "ongoing": ("진행 중", ("SUBMITTED", "REVIEWING")),
    "returned": ("반송·반려", ("SUPPLEMENT", "REJECTED")),
    "approved": ("승인", ("APPROVED",)),
    "draft": ("임시 저장·취소", ("DRAFT", "CANCELED")),
}


# ---------------------------------------------------------------- 증빙 보기 (본인 또는 관리자, 내려받기 없음)
def _view_only(data, mimetype):
    """화면에서 보기만: 내려받기 이름을 주지 않고, 브라우저·프록시에 남기지 않는다."""
    res = send_file(io.BytesIO(data), mimetype=mimetype, as_attachment=False, max_age=0)
    res.headers["Content-Disposition"] = "inline"
    res.headers["Cache-Control"] = "no-store, private"
    res.headers["X-Content-Type-Options"] = "nosniff"
    return res


@bp.route("/files/<int:att_id>")
@login_required
def download(att_id):
    att = get_db().execute(
        """SELECT t.*, a.user_id FROM attachment t JOIN application a ON a.id=t.application_id
           WHERE t.id=?""", (att_id,)).fetchone()
    if att is None or att["deleted_at"]:
        abort(404)
    if g.user["role"] != "ADMIN" and att["user_id"] != g.user["id"]:
        abort(403)
    try:
        data = S.read_attachment(att)
    except FileNotFoundError:
        abort(404)
    return _view_only(data, att["mime_type"])


@bp.route("/returned/<int:rf_id>")
@login_required
def returned_preview(rf_id):
    """자동 반송된 서류의 '가린 사본' (원본은 저장하지 않음)."""
    rf = get_db().execute(
        """SELECT r.*, a.user_id FROM returned_file r JOIN application a ON a.id=r.application_id
           WHERE r.id=?""", (rf_id,)).fetchone()
    if rf is None or not rf["preview_path"]:
        abort(404)
    if g.user["role"] != "ADMIN" and rf["user_id"] != g.user["id"]:
        abort(403)
    try:
        data = storage.read(rf["preview_path"])
    except FileNotFoundError:
        abort(404)
    return _view_only(data, rf["preview_mime"])


# ---------------------------------------------------------------- 회사 규정 (보기 전용)
@bp.route("/regulations")
@employee_required
def regulations():
    """우리 회사 복리후생 규정표(종류별)와 규정 원문."""
    db = get_db()
    cid = g.user["company_id"]
    groups = [(name, desc, items, R.examples(items)) for name, desc, items in R.by_type(R.active_rules(db, cid))]
    return render_template("employee/regulations.html", groups=groups, doc=R.current_doc(db, cid),
                           version_info=R.version_info(db, cid, g.user["company_name"]))


@bp.route("/regulations/doc/<int:doc_id>")
@login_required
def regulation_doc(doc_id):
    """규정 원문 PDF를 화면에서 연다. 관리자는 모든 회사, 직원은 자기 회사 것만."""
    doc = get_db().execute("SELECT * FROM regulation_doc WHERE id=?", (doc_id,)).fetchone()
    if doc is None:
        abort(404)
    if g.user["role"] != "ADMIN" and doc["company_id"] != g.user["company_id"]:
        abort(403)
    try:
        data = storage.read(doc["stored_path"])
    except FileNotFoundError:
        abort(404)
    return send_file(io.BytesIO(data), mimetype="application/pdf", download_name=doc["original_name"],
                     as_attachment=False, max_age=0)
