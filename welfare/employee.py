from datetime import date

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, send_file, url_for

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
    sums = db.execute(
        """SELECT COALESCE(SUM(CASE WHEN tx_type='EVENT_PAY' THEN amount END),0) AS event_pay,
                  COALESCE(-SUM(CASE WHEN tx_type='WELFARE_USE' THEN amount END),0) AS welfare_use
           FROM point_ledger WHERE user_id=? AND substr(created_at,1,4)=?""", (uid, year)).fetchone()
    return render_template("employee/dashboard.html", balance=S.balance(db, uid),
                           ongoing=ongoing, notes=notes, sums=sums,
                           event_usage=S.event_usage(db, uid, date.today().year),
                           welfare_usage=S.welfare_usage(db, uid))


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
    policies = db.execute(
        "SELECT * FROM event_policy WHERE is_active=1 ORDER BY category, id").fetchall()
    exclude = app_row["id"] if app_row else 0
    ev = S.parse_date(form.get("event_date"))
    return render_template(
        "employee/apply_form.html", form=form, app=app_row, attachments=attachments,
        policies=policies, welfare_items=S.WELFARE_ITEMS,
        balance=S.balance(db, g.user["id"]),
        event_usage=S.event_usage(db, g.user["id"], (ev or date.today()).year, exclude),
        welfare_usage=S.welfare_usage(db, g.user["id"], exclude),
        deadline_days=current_app.config["EVENT_DEADLINE_DAYS"],
        max_files=current_app.config["MAX_FILES_PER_APP"],
    ), status


def _save_application(app_row=None):
    """신청서 저장. 성공하면 redirect, 실패하면 폼을 다시 그린다."""
    db = get_db()
    cfg = current_app.config
    uid = g.user["id"]
    f = request.form
    submit = f.get("action") == "submit"
    today = date.today()

    form = {
        "app_type": f.get("app_type", ""),
        "policy_id": S.parse_int(f.get("policy_id")),
        "welfare_item": f.get("welfare_item") or None,
        "event_date": f.get("event_date") or None,
        "amount": S.parse_int(f.get("amount"), 0),
        "reason": f.get("reason", "").strip()[:1000],
    }
    errors = []
    ev = S.parse_date(form["event_date"])
    if form["event_date"] and ev is None:
        errors.append("날짜 형식이 올바르지 않습니다.")

    if form["app_type"] == "EVENT":
        form["welfare_item"] = None
        policy = None
        if form["policy_id"]:
            policy = db.execute("SELECT * FROM event_policy WHERE id=? AND is_active=1",
                                (form["policy_id"],)).fetchone()
        if policy is None:
            errors.append("경조사 구분을 선택해 주세요.")
        else:
            form["amount"] = policy["amount"]
        if ev is None and not form["event_date"]:
            errors.append("경조사 발생일을 입력해 주세요.")
        elif ev is not None and (today - ev).days > cfg["EVENT_DEADLINE_DAYS"]:
            errors.append(f"경조사 발생일로부터 {cfg['EVENT_DEADLINE_DAYS']}일이 지나 신청할 수 없습니다.")
        if policy is not None and ev is not None:
            dup = db.execute(
                """SELECT id FROM application WHERE user_id=? AND policy_id=? AND event_date=?
                   AND status NOT IN ('REJECTED','CANCELED') AND id != ?""",
                (uid, policy["id"], ev.isoformat(), app_row["id"] if app_row else 0)).fetchone()
            if dup:
                errors.append(f"같은 경조사 신청이 이미 있습니다. (신청번호 {dup['id']})")
            elif submit:
                usage = S.event_usage(db, uid, ev.year, app_row["id"] if app_row else 0)
                if form["amount"] > usage["remaining"]:
                    errors.append(S.over_limit_message(usage, form["amount"]))
    elif form["app_type"] == "WELFARE":
        form["policy_id"] = None
        if form["welfare_item"] not in S.WELFARE_ITEMS:
            errors.append("복지포인트 사용 항목을 선택해 주세요.")
        if form["amount"] <= 0:
            errors.append("사용 금액을 1원 이상 입력해 주세요.")
        elif submit:
            usage = S.welfare_usage(db, uid, app_row["id"] if app_row else 0)
            if form["amount"] > usage["remaining"]:
                errors.append(S.over_limit_message(usage, form["amount"]))
    else:
        errors.append("신청 유형을 선택해 주세요.")

    new_files, file_errors = S.read_uploads(request.files.getlist("files"))
    errors += file_errors
    existing = db.execute("SELECT * FROM attachment WHERE application_id=?",
                          (app_row["id"] if app_row else 0,)).fetchall()
    if len(existing) + len(new_files) > cfg["MAX_FILES_PER_APP"]:
        errors.append(f"증빙 파일은 신청 1건당 {cfg['MAX_FILES_PER_APP']}개까지 올릴 수 있습니다.")
    if submit and not file_errors and len(existing) + len(new_files) == 0:
        errors.append("증빙 서류를 1개 이상 첨부해 주세요.")

    if errors:
        for e in errors:
            flash(e, "error")
        return _form_page(form, app_row, existing, status=400)

    if submit:
        status, submitted_at = "SUBMITTED", now_str()
    else:
        status = app_row["status"] if app_row else "DRAFT"
        submitted_at = app_row["submitted_at"] if app_row else None

    values = (form["app_type"], form["policy_id"], form["welfare_item"],
              ev.isoformat() if ev else None, form["amount"], form["reason"], status, submitted_at)
    if app_row is None:
        cur = db.execute(
            """INSERT INTO application (app_type, policy_id, welfare_item, event_date, amount, reason,
                                        status, submitted_at, user_id) VALUES (?,?,?,?,?,?,?,?,?)""",
            (*values, uid))
        app_id = cur.lastrowid
    else:
        app_id = app_row["id"]
        db.execute(
            """UPDATE application SET app_type=?, policy_id=?, welfare_item=?, event_date=?, amount=?,
                      reason=?, status=?, submitted_at=? WHERE id=?""", (*values, app_id))
    S.save_uploads(db, app_id, new_files)

    if submit:
        resubmit = app_row is not None and app_row["status"] == "SUPPLEMENT"
        S.notify_admins(db, f"{g.user['name']}님의 신청 {'재제출' if resubmit else '접수'} (신청번호 {app_id})",
                        url_for("admin.application_detail", app_id=app_id))
        audit("APP_RESUBMIT" if resubmit else "APP_SUBMIT", f"application:{app_id}", commit=False)
        flash("신청을 제출했습니다. 관리자 검토 후 결과를 알려드립니다.", "success")
    else:
        flash("임시저장했습니다.", "success")
    db.commit()
    return redirect(url_for("employee.application_detail", app_id=app_id))


@bp.route("/apply/new", methods=["GET", "POST"])
@employee_required
def apply_new():
    if request.method == "POST":
        return _save_application()
    app_type = request.args.get("type", "EVENT")
    return _form_page({"app_type": app_type if app_type in S.TYPE_LABELS else "EVENT"})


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
                           editable=row["status"] in S.EDITABLE_STATUSES)


@bp.route("/apply/<int:app_id>/edit", methods=["GET", "POST"])
@employee_required
def application_edit(app_id):
    row = _own_application(app_id)
    if row["status"] not in S.EDITABLE_STATUSES:
        flash("임시저장 또는 보완요청 상태에서만 수정할 수 있습니다.", "error")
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
        flash("임시저장 또는 제출됨 상태에서만 취소할 수 있습니다.", "error")
    else:
        db = get_db()
        db.execute("UPDATE application SET status='CANCELED' WHERE id=? AND status IN ('DRAFT','SUBMITTED')",
                   (app_id,))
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
@bp.route("/my/applications")
@employee_required
def my_applications():
    status = request.args.get("status", "")
    sql = S.APP_SELECT + " WHERE a.user_id=?"
    params = [g.user["id"]]
    if status in S.STATUS_LABELS:
        sql += " AND a.status=?"
        params.append(status)
    sql += " ORDER BY a.id DESC"
    rows, pager = S.paginate(get_db(), sql, params)
    return render_template("employee/applications.html", rows=rows, pager=pager, status=status)


@bp.route("/my/points")
@employee_required
def my_points():
    db = get_db()
    rows, pager = S.paginate(
        db, "SELECT * FROM point_ledger WHERE user_id=? ORDER BY id DESC", [g.user["id"]])
    return render_template("employee/points.html", rows=rows, pager=pager,
                           balance=S.balance(db, g.user["id"]))


# ---------------------------------------------------------------- 증빙 다운로드 (본인 또는 관리자)
@bp.route("/files/<int:att_id>")
@login_required
def download(att_id):
    att = get_db().execute(
        """SELECT t.*, a.user_id FROM attachment t JOIN application a ON a.id=t.application_id
           WHERE t.id=?""", (att_id,)).fetchone()
    if att is None:
        abort(404)
    if g.user["role"] != "ADMIN" and att["user_id"] != g.user["id"]:
        abort(403)
    try:
        path = S.attachment_path(att)
    except FileNotFoundError:
        abort(404)
    if not path.exists():
        abort(404)
    return send_file(path, mimetype=att["mime_type"], download_name=att["original_name"],
                     as_attachment=request.args.get("dl") == "1", max_age=0)
