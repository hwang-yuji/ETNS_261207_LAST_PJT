"""PRD 8장 인수 조건 테스트.

실행 (SQLite):      .\\.venv\\Scripts\\python.exe -m unittest discover -s welfare/tests -t .
실행 (PostgreSQL):  $env:WELFARE_TEST_DATABASE_URL = "postgresql://..."  후 같은 명령
                    → 그 DB의 welfare_test 스키마를 테스트마다 지우고 다시 만듭니다. (public은 건드리지 않음)
"""
import io
import os
import secrets
import shutil
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from welfare import create_app
from welfare.db import connect

PDF = b"%PDF-1.4\n% test document\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
ADMIN_PW = "Admin!2345"
EMP_PW = "Welfare#2026"

PG_URL = os.environ.get("WELFARE_TEST_DATABASE_URL")
PG_SCHEMA = "welfare_test"
PG_SCHEMA_SQL = (Path(__file__).resolve().parents[2] / "supabase" / "migrations"
                 / "20261207010000_welfare_schema.sql")


def reset_pg_schema():
    conn = connect(PG_URL)
    try:
        conn.execute(f'DROP SCHEMA IF EXISTS "{PG_SCHEMA}" CASCADE')
        conn.execute(f'CREATE SCHEMA "{PG_SCHEMA}"')
        conn.execute(f'SET search_path TO "{PG_SCHEMA}"')
        conn._conn.execute(PG_SCHEMA_SQL.read_text(encoding="utf-8"))
        conn.commit()
    finally:
        conn.close()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self._conns = []
        overrides = {
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "INSTANCE_DIR": self.tmp,
            "DATABASE": self.tmp / "test.db",
            "UPLOAD_DIR": self.tmp / "uploads",
            "SUPABASE_URL": None,  # 증빙 파일은 항상 임시 폴더에
        }
        if PG_URL:
            reset_pg_schema()
            overrides.update(DATABASE_URL=PG_URL, DB_SCHEMA=PG_SCHEMA)
        self.app = create_app(overrides)
        self.admin = self.app.test_client()
        self.login(self.admin, "admin", "12345", admin=True)
        self.post(self.admin, "/password/change",
                  {"current_password": "12345", "new_password": ADMIN_PW, "new_password2": ADMIN_PW})

    def tearDown(self):
        for c in self._conns:
            c.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ------------------------------------------------------------ helpers
    def db(self):
        if PG_URL:
            conn = connect(PG_URL, PG_SCHEMA)
            self._conns.append(conn)
            return conn
        return connect(self.app.config["DATABASE"])

    def token(self, client):
        with client.session_transaction() as s:
            if "_csrf" not in s:
                s["_csrf"] = secrets.token_urlsafe(16)
            return s["_csrf"]

    def post(self, client, url, data=None, **kw):
        data = dict(data or {})
        data["csrf_token"] = self.token(client)
        return client.post(url, data=data, **kw)

    def login(self, client, emp_no, pw, admin=False):
        return self.post(client, "/admin/login" if admin else "/login", {"emp_no": emp_no, "password": pw})

    def create_employee(self, emp_no, name="직원"):
        r = self.post(self.admin, "/admin/users/new",
                      {"emp_no": emp_no, "name": name, "role": "EMPLOYEE", "department_id": "1"})
        self.assertEqual(r.status_code, 302, r.get_data(as_text=True))
        with self.db() as c:
            return c.execute("SELECT id FROM user WHERE emp_no=?", (emp_no,)).fetchone()["id"]

    def employee_client(self, emp_no, name="직원"):
        uid = self.create_employee(emp_no, name)
        client = self.app.test_client()
        self.login(client, emp_no, "12345")
        r = self.post(client, "/password/change",
                      {"current_password": "12345", "new_password": EMP_PW, "new_password2": EMP_PW})
        self.assertEqual(r.status_code, 302)
        return client, uid

    def apply_event(self, client, policy_id=1, event_date=None, files=None, action="submit"):
        data = {"app_type": "EVENT", "policy_id": str(policy_id),
                "event_date": (event_date or date.today()).isoformat(), "reason": "테스트", "action": action}
        data["files"] = files if files is not None else [(io.BytesIO(PDF), "증빙.pdf")]
        return self.post(client, "/apply/new", data, content_type="multipart/form-data")

    def apply_welfare(self, client, amount, files=None):
        data = {"app_type": "WELFARE", "welfare_item": "건강검진", "amount": str(amount),
                "event_date": date.today().isoformat(), "action": "submit",
                "files": files if files is not None else [(io.BytesIO(PNG), "영수증.png")]}
        return self.post(client, "/apply/new", data, content_type="multipart/form-data")

    def last_app_id(self):
        with self.db() as c:
            return c.execute("SELECT MAX(id) FROM application").fetchone()[0]

    def balance(self, uid):
        with self.db() as c:
            return c.execute("SELECT COALESCE(SUM(amount),0) FROM point_ledger WHERE user_id=?",
                             (uid,)).fetchone()[0]

    def audit_actions(self):
        with self.db() as c:
            return {r[0] for r in c.execute("SELECT action FROM audit_log")}


class AcceptanceTest(Base):
    # 1
    def test_new_employee_must_change_initial_password(self):
        self.create_employee("E001")
        c = self.app.test_client()
        r = self.login(c, "E001", "12345")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/password/change", r.headers["Location"])
        for url in ("/", "/apply/new", "/my/points"):
            r = c.get(url)
            self.assertEqual(r.status_code, 302, url)
            self.assertIn("/password/change", r.headers["Location"])

    # 2
    def test_password_policy(self):
        self.create_employee("E002")
        c = self.app.test_client()
        self.login(c, "E002", "12345")
        for bad in ("12345", "abc1234", "abcdefgh", "E002"):
            r = self.post(c, "/password/change",
                          {"current_password": "12345", "new_password": bad, "new_password2": bad})
            self.assertEqual(r.status_code, 400, bad)
        r = self.post(c, "/password/change",
                      {"current_password": "12345", "new_password": EMP_PW, "new_password2": EMP_PW})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(c.get("/").status_code, 200)

    # 3
    def test_lock_after_five_failures_and_admin_unlock(self):
        c, uid = self.employee_client("E003")
        self.post(c, "/logout")
        for _ in range(5):
            self.assertEqual(self.login(c, "E003", "wrong-pw").status_code, 401)
        r = self.login(c, "E003", EMP_PW)
        self.assertEqual(r.status_code, 401)
        self.assertIn("잠겼습니다", r.get_data(as_text=True))
        self.post(self.admin, f"/admin/users/{uid}/unlock")
        self.assertEqual(self.login(c, "E003", EMP_PW).status_code, 302)

    # 4
    def test_employee_cannot_use_admin(self):
        c, _ = self.employee_client("E004")
        self.post(c, "/logout")
        r = self.login(c, "E004", EMP_PW, admin=True)
        self.assertEqual(r.status_code, 403)
        with c.session_transaction() as s:
            self.assertNotIn("uid", s)
        self.login(c, "E004", EMP_PW)
        for url in ("/admin/", "/admin/users", "/admin/applications", "/admin/points"):
            self.assertEqual(c.get(url).status_code, 403, url)
        r = self.post(c, "/admin/points/adjust", {"emp_no": "E004", "amount": "999999", "memo": "x"})
        self.assertEqual(r.status_code, 403)
        # 관리자도 직원 로그인 화면으로는 못 들어간다
        other = self.app.test_client()
        self.assertEqual(self.login(other, "admin", ADMIN_PW).status_code, 403)

    # 5
    def test_cannot_see_other_employees_application(self):
        a, _ = self.employee_client("E005", "직원A")
        b, _ = self.employee_client("E006", "직원B")
        self.apply_event(a)
        app_id = self.last_app_id()
        with self.db() as conn:
            att_id = conn.execute("SELECT id FROM attachment WHERE application_id=?", (app_id,)).fetchone()[0]
        self.assertEqual(a.get(f"/apply/{app_id}").status_code, 200)
        r = a.get(f"/files/{att_id}")
        self.assertEqual(r.status_code, 200)
        r.close()
        self.assertEqual(b.get(f"/apply/{app_id}").status_code, 403)
        self.assertEqual(b.get(f"/files/{att_id}").status_code, 403)
        self.assertEqual(self.post(b, f"/apply/{app_id}/cancel").status_code, 403)
        r = self.admin.get(f"/files/{att_id}")
        self.assertEqual(r.status_code, 200)
        r.close()

    # 6
    def test_upload_validation(self):
        c, _ = self.employee_client("E007")
        cases = [
            [(io.BytesIO(b"MZ\x90\x00"), "virus.exe")],
            [(io.BytesIO(b"just text, not a pdf"), "fake.pdf")],
            [(io.BytesIO(PNG), "image.pdf")],
            [(io.BytesIO(b"%PDF-" + b"0" * (10 * 1024 * 1024)), "big.pdf")],
            [(io.BytesIO(PDF), f"f{i}.pdf") for i in range(6)],
            [],
        ]
        for files in cases:
            r = self.apply_event(c, files=files)
            self.assertEqual(r.status_code, 400, files and files[0][1])
        with self.db() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM application").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM attachment").fetchone()[0], 0)
        self.assertEqual(self.apply_event(c).status_code, 302)
        stored = list((self.tmp / "uploads").rglob("*.pdf"))
        self.assertEqual(len(stored), 1)
        self.assertNotIn("증빙", stored[0].name)          # UUID 파일명으로 저장

    # 7
    def test_event_approval_pays_points(self):
        c, uid = self.employee_client("E008")
        self.apply_event(c, policy_id=1)                     # 결혼(본인) 500,000
        app_id = self.last_app_id()
        self.post(self.admin, f"/admin/applications/{app_id}/review")
        r = self.post(self.admin, f"/admin/applications/{app_id}/decide", {"decision": "approve"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.balance(uid), 500000)
        with self.db() as conn:
            row = conn.execute("SELECT status FROM application WHERE id=?", (app_id,)).fetchone()
        self.assertEqual(row["status"], "APPROVED")
        # 같은 건을 다시 승인해도 두 번 지급되지 않는다
        self.post(self.admin, f"/admin/applications/{app_id}/decide", {"decision": "approve"})
        self.assertEqual(self.balance(uid), 500000)

    # 8
    def test_welfare_over_balance_cannot_be_approved(self):
        c, uid = self.employee_client("E009")
        self.assertEqual(self.apply_welfare(c, 1000).status_code, 400)       # 잔액 0
        self.post(self.admin, "/admin/points/adjust", {"emp_no": "E009", "amount": "100000", "memo": "테스트 지급"})
        self.assertEqual(self.apply_welfare(c, 80000).status_code, 302)
        app_id = self.last_app_id()
        self.post(self.admin, "/admin/points/adjust", {"emp_no": "E009", "amount": "-50000", "memo": "회수"})
        self.post(self.admin, f"/admin/applications/{app_id}/decide", {"decision": "approve"})
        self.assertEqual(self.balance(uid), 50000)
        with self.db() as conn:
            self.assertEqual(conn.execute("SELECT status FROM application WHERE id=?", (app_id,)).fetchone()[0],
                             "SUBMITTED")
        self.post(self.admin, "/admin/points/adjust", {"emp_no": "E009", "amount": "50000", "memo": "재지급"})
        self.post(self.admin, f"/admin/applications/{app_id}/decide", {"decision": "approve"})
        self.assertEqual(self.balance(uid), 20000)

    # 9
    def test_reject_and_supplement_need_reason(self):
        c, _ = self.employee_client("E010")
        self.apply_event(c)
        app_id = self.last_app_id()
        for decision in ("reject", "supplement"):
            self.post(self.admin, f"/admin/applications/{app_id}/decide", {"decision": decision, "reason": ""})
            with self.db() as conn:
                self.assertEqual(conn.execute("SELECT status FROM application WHERE id=?", (app_id,)).fetchone()[0],
                                 "SUBMITTED")
        self.post(self.admin, f"/admin/applications/{app_id}/decide",
                  {"decision": "supplement", "reason": "가족관계증명서를 추가해 주세요"})
        page = c.get(f"/apply/{app_id}").get_data(as_text=True)
        self.assertIn("가족관계증명서를 추가해 주세요", page)
        # 보완 후 재제출 → 반려
        r = self.post(c, f"/apply/{app_id}/edit",
                      {"app_type": "EVENT", "policy_id": "1", "event_date": date.today().isoformat(),
                       "action": "submit", "files": [(io.BytesIO(PDF), "가족관계.pdf")]},
                      content_type="multipart/form-data")
        self.assertEqual(r.status_code, 302)
        self.post(self.admin, f"/admin/applications/{app_id}/decide", {"decision": "reject", "reason": "기준 미충족"})
        self.assertIn("기준 미충족", c.get(f"/apply/{app_id}").get_data(as_text=True))

    # 10
    def test_audit_log_records_actions(self):
        c, uid = self.employee_client("E011")
        self.apply_event(c)
        app_id = self.last_app_id()
        self.post(self.admin, f"/admin/applications/{app_id}/decide", {"decision": "approve"})
        self.login(self.app.test_client(), "E011", "bad-password")
        self.post(self.admin, f"/admin/users/{uid}/reset-password")
        self.post(self.admin, "/admin/points/adjust", {"emp_no": "E011", "amount": "10", "memo": "x"})
        e2 = self.create_employee("E012")
        self.post(self.admin, f"/admin/users/{e2}/edit", {"name": "직원", "role": "ADMIN", "is_active": "1"})
        actions = self.audit_actions()
        for expected in ("LOGIN_OK", "LOGIN_FAIL", "PW_CHANGE", "PW_RESET", "POINT_ADJUST", "USER_CREATE",
                         "ROLE_CHANGE", "APP_SUBMIT", "APP_APPROVE"):
            self.assertIn(expected, actions)
        self.assertEqual(self.admin.get("/admin/audit").status_code, 200)


class SupportLimitTest(Base):
    """PRD 3.3.4, REQ-14~16, 인수 조건 11·12."""
    OVER = "지원 범위를 초과하여 지원할 수 없습니다"

    def set_limit(self, amount):
        r = self.post(self.admin, "/admin/settings/event-limit", {"limit": str(amount)})
        self.assertEqual(r.status_code, 302)

    def approve(self, app_id):
        return self.post(self.admin, f"/admin/applications/{app_id}/decide", {"decision": "approve"})

    def status(self, app_id):
        with self.db() as conn:
            return conn.execute("SELECT status FROM application WHERE id=?", (app_id,)).fetchone()[0]

    # 11
    def test_dashboard_shows_limit_used_and_remaining(self):
        c, _ = self.employee_client("L001")
        self.set_limit(600000)
        self.apply_event(c, policy_id=1)                 # 결혼(본인) 500,000
        self.approve(self.last_app_id())
        page = c.get("/").get_data(as_text=True)
        for text in ("총 지원가능 금액", "600,000P", "지원받은 금액", "500,000P", "남은 금액", "100,000P"):
            self.assertIn(text, page)
        form = c.get("/apply/new").get_data(as_text=True)
        self.assertIn('data-remaining="100000"', form)

    # 12
    def test_event_over_limit_is_blocked_with_message(self):
        c, _ = self.employee_client("L002")
        self.set_limit(600000)
        self.assertEqual(self.apply_event(c, policy_id=1).status_code, 302)      # 500,000 심사 중
        r = self.apply_event(c, policy_id=5, event_date=date.today() - timedelta(days=1))   # 200,000
        self.assertEqual(r.status_code, 400)
        page = r.get_data(as_text=True)
        self.assertIn(self.OVER, page)
        self.assertIn("남은 금액은 100,000P", page)
        # 임시저장은 한도와 관계없이 된다
        r = self.apply_event(c, policy_id=5, event_date=date.today() - timedelta(days=1), action="draft")
        self.assertEqual(r.status_code, 302)

    def test_pending_applications_count_against_limit(self):
        c, _ = self.employee_client("L003")
        self.assertEqual(self.apply_event(c, policy_id=1).status_code, 302)      # 500,000
        self.assertEqual(self.apply_event(c, policy_id=2).status_code, 302)      # 300,000 → 남은 200,000
        r = self.apply_event(c, policy_id=4)                                     # 500,000
        self.assertEqual(r.status_code, 400)
        self.assertIn(self.OVER, r.get_data(as_text=True))
        self.assertEqual(self.apply_event(c, policy_id=6).status_code, 302)      # 200,000 딱 맞음

    def test_approval_rechecks_limit(self):
        c, uid = self.employee_client("L004")
        self.apply_event(c, policy_id=1)                                         # 500,000
        app_id = self.last_app_id()
        self.set_limit(400000)
        page = self.admin.get(f"/admin/applications/{app_id}").get_data(as_text=True)
        self.assertIn(self.OVER, page)
        self.approve(app_id)
        self.assertEqual(self.status(app_id), "SUBMITTED")
        self.assertEqual(self.balance(uid), 0)
        self.set_limit(500000)
        self.approve(app_id)
        self.assertEqual(self.status(app_id), "APPROVED")
        self.assertIn("LIMIT_UPDATE", self.audit_actions())

    def test_welfare_pending_counts_against_balance(self):
        c, _ = self.employee_client("L005")
        self.post(self.admin, "/admin/points/adjust", {"emp_no": "L005", "amount": "100000", "memo": "지급"})
        self.assertEqual(self.apply_welfare(c, 70000).status_code, 302)
        r = self.apply_welfare(c, 40000)
        self.assertEqual(r.status_code, 400)
        self.assertIn(self.OVER, r.get_data(as_text=True))
        self.assertEqual(self.apply_welfare(c, 30000).status_code, 302)

    def test_supplement_resubmit_does_not_count_itself(self):
        c, _ = self.employee_client("L006")
        self.set_limit(500000)
        self.apply_event(c, policy_id=1)                                         # 한도를 꽉 채움
        app_id = self.last_app_id()
        self.post(self.admin, f"/admin/applications/{app_id}/decide",
                  {"decision": "supplement", "reason": "증빙 추가"})
        r = self.post(c, f"/apply/{app_id}/edit",
                      {"app_type": "EVENT", "policy_id": "1", "event_date": date.today().isoformat(),
                       "action": "submit", "files": [(io.BytesIO(PDF), "추가.pdf")]},
                      content_type="multipart/form-data")
        self.assertEqual(r.status_code, 302)

    def test_limit_must_be_positive(self):
        self.post(self.admin, "/admin/settings/event-limit", {"limit": "0"})
        page = self.admin.get("/admin/policies").get_data(as_text=True)
        self.assertIn('value="1000000"', page)


class RuleTest(Base):
    def test_event_deadline_and_duplicate(self):
        c, _ = self.employee_client("E020")
        r = self.apply_event(c, event_date=date.today() - timedelta(days=91))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.apply_event(c, event_date=date.today() - timedelta(days=90)).status_code, 302)
        r = self.apply_event(c, event_date=date.today() - timedelta(days=90))
        self.assertEqual(r.status_code, 400)
        self.assertIn("이미 있습니다", r.get_data(as_text=True))

    def test_cancel_then_reapply_allowed(self):
        c, _ = self.employee_client("E021")
        self.apply_event(c)
        app_id = self.last_app_id()
        self.post(c, f"/apply/{app_id}/cancel")
        self.assertEqual(self.apply_event(c).status_code, 302)

    def test_last_admin_cannot_be_demoted(self):
        r = self.post(self.admin, "/admin/users/1/edit", {"name": "관리자", "role": "EMPLOYEE", "is_active": "1"})
        self.assertEqual(r.status_code, 400)
        with self.db() as conn:
            self.assertEqual(conn.execute("SELECT role FROM user WHERE id=1").fetchone()[0], "ADMIN")

    def test_csrf_required(self):
        r = self.admin.post("/admin/points/adjust", data={"emp_no": "admin", "amount": "1", "memo": "x"})
        self.assertEqual(r.status_code, 400)

    def test_deactivated_user_logged_out(self):
        c, uid = self.employee_client("E022")
        self.post(self.admin, f"/admin/users/{uid}/edit", {"name": "직원", "role": "EMPLOYEE", "is_active": "0"})
        self.assertEqual(c.get("/").status_code, 302)
        self.assertEqual(self.login(c, "E022", EMP_PW).status_code, 401)

    def test_csv_import(self):
        csv_text = ("사번,이름,부서,직급,입사일,이메일,연락처,역할\n"
                    "C001,김하나,신규팀,사원,2024-01-02,a@b.com,,직원\n"
                    "C002,,개발팀,,,,,직원\n"
                    "C001,중복,개발팀,,,,,직원\n"
                    "C003,이관리,,,,,,관리자\n"
                    "C004,역할오류,,,,,,사장\n")
        r = self.post(self.admin, "/admin/users/import",
                      {"csv_file": (io.BytesIO(csv_text.encode("utf-8-sig")), "users.csv")},
                      content_type="multipart/form-data")
        self.assertEqual(r.status_code, 302)
        with self.db() as conn:
            rows = {r["emp_no"]: r["role"] for r in conn.execute("SELECT emp_no, role FROM user")}
            self.assertTrue(conn.execute("SELECT 1 FROM department WHERE name='신규팀'").fetchone())
        self.assertEqual(rows.get("C001"), "EMPLOYEE")
        self.assertEqual(rows.get("C003"), "ADMIN")
        self.assertNotIn("C002", rows)
        self.assertNotIn("C004", rows)

    def test_annual_grant_once_per_year(self):
        _, uid = self.employee_client("E023")
        self.post(self.admin, "/admin/points/grant", {"amount": "1000000"})
        self.post(self.admin, "/admin/points/grant", {"amount": "1000000"})
        self.assertEqual(self.balance(uid), 1000000)

    def test_all_pages_render(self):
        c, _ = self.employee_client("E024")
        self.apply_event(c)
        app_id = self.last_app_id()
        for url in ("/admin/", "/admin/users", "/admin/users/new", "/admin/users/2/edit", "/admin/departments",
                    "/admin/applications", "/admin/applications?status=all", f"/admin/applications/{app_id}",
                    "/admin/points", "/admin/policies", "/admin/reports", "/admin/reports/export.csv",
                    "/admin/audit", "/admin/users/import/sample.csv"):
            self.assertEqual(self.admin.get(url).status_code, 200, url)
        for url in ("/", "/apply/new", "/apply/new?type=WELFARE", f"/apply/{app_id}", "/my/applications",
                    "/my/points", "/password/change"):
            self.assertEqual(c.get(url).status_code, 200, url)


if __name__ == "__main__":
    unittest.main()
