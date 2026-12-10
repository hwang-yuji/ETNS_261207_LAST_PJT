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
PG_MIGRATIONS = sorted((Path(__file__).resolve().parents[2] / "supabase" / "migrations").glob("*_welfare_*.sql"))


def reset_pg_schema():
    conn = connect(PG_URL)
    try:
        conn.execute(f'DROP SCHEMA IF EXISTS "{PG_SCHEMA}" CASCADE')
        conn.execute(f'CREATE SCHEMA "{PG_SCHEMA}"')
        conn.execute(f'SET search_path TO "{PG_SCHEMA}"')
        for sql_file in PG_MIGRATIONS:
            if "storage" not in sql_file.name:
                conn._conn.execute(sql_file.read_text(encoding="utf-8"))
        conn.commit()
    finally:
        conn.close()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self._conns = []
        self._uids = {}
        overrides = {
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "INSTANCE_DIR": self.tmp,
            "DATABASE": self.tmp / "test.db",
            "UPLOAD_DIR": self.tmp / "uploads",
            "SUPABASE_URL": None,  # 증빙 파일은 항상 임시 폴더에
            "FAQ_AI_DISABLED": True,  # 테스트에서 외부 AI를 부르지 않는다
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

    def create_employee(self, emp_no, name="직원", department_id="1"):
        r = self.post(self.admin, "/admin/users/new",
                      {"emp_no": emp_no, "name": name, "role": "EMPLOYEE", "department_id": department_id})
        self.assertEqual(r.status_code, 302, r.get_data(as_text=True))
        with self.db() as c:
            return c.execute("SELECT id FROM user WHERE emp_no=?", (emp_no,)).fetchone()["id"]

    def employee_client(self, emp_no, name="직원", department_id="1"):
        uid = self.create_employee(emp_no, name, department_id)
        client = self.app.test_client()
        self._uids[id(client)] = uid
        self.login(client, emp_no, "12345")
        r = self.post(client, "/password/change",
                      {"current_password": "12345", "new_password": EMP_PW, "new_password2": EMP_PW})
        self.assertEqual(r.status_code, 302)
        return client, uid

    def member_of(self, uid, relation, name=None):
        """직원의 가족 1명(관계별)을 찾거나 등록한다."""
        with self.db() as conn:
            row = conn.execute("SELECT id FROM family_member WHERE user_id=? AND relation=? ORDER BY id",
                               (uid, relation)).fetchone()
            if row:
                return row["id"]
            cid = conn.execute("SELECT company_id FROM user WHERE id=?", (uid,)).fetchone()[0]
            new_id = conn.execute("INSERT INTO family_member (company_id, user_id, relation, name, birth_date) "
                                  "VALUES (?,?,?,?,'1990-01-01')", (cid, uid, relation, name or relation)).lastrowid
            conn.commit()
            return new_id

    def spouse_of(self, uid):
        """본인 결혼은 혼인 상대가 필요하다."""
        return self.member_of(uid, "SPOUSE", "배우자")

    def apply_event(self, client, policy_id=1, event_date=None, files=None, action="submit", beneficiary="auto",
                    partner=None):
        """beneficiary='auto': 규정표 항목의 첫 번째 지원 대상 관계로 대상자를 고른다 (본인 결혼이면 배우자도)."""
        uid = self._uids.get(id(client))
        if beneficiary == "auto":
            with self.db() as conn:
                rel = conn.execute("SELECT relations FROM event_policy WHERE id=?", (policy_id,)).fetchone()
            first = (rel["relations"] or "SELF").split(",")[0] if rel else "SELF"
            beneficiary = "self" if first == "SELF" or uid is None else self.member_of(uid, first)
            if beneficiary == "self" and partner is None and uid is not None:
                partner = self.spouse_of(uid)
        data = {"app_type": "EVENT", "beneficiary": str(beneficiary), "partner": str(partner or ""),
                "policy_id": str(policy_id),
                "event_date": (event_date or date.today()).isoformat(), "reason": "테스트", "action": action}
        data["files"] = files if files is not None else [(io.BytesIO(PDF), "증빙.pdf")]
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
        for url in ("/", "/apply/new", "/my/applications"):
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
        for url in ("/admin/", "/admin/users", "/admin/applications", "/admin/companies"):
            self.assertEqual(c.get(url).status_code, 403, url)
        r = self.post(c, "/admin/companies", {"name": "해킹"})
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

    # 8 복지포인트는 없앴다: WELFARE로 보내도 경조사로만 처리된다
    def test_welfare_points_removed(self):
        c, _ = self.employee_client("E009")
        r = self.post(c, "/apply/new", {"app_type": "WELFARE", "welfare_item": "건강검진", "amount": "1000",
                                        "event_date": date.today().isoformat(), "action": "submit",
                                        "files": [(io.BytesIO(PNG), "영수증.png")]},
                      content_type="multipart/form-data")
        self.assertEqual(r.status_code, 400)
        self.assertIn("지원 항목을 선택해 주세요", r.get_data(as_text=True))
        self.assertNotIn("복지포인트", c.get("/apply/new?type=경조사").get_data(as_text=True))
        self.assertNotIn("복지포인트", c.get("/").get_data(as_text=True))
        self.assertEqual(c.get("/my/points").status_code, 404)
        self.assertEqual(self.admin.get("/admin/points").status_code, 404)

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
                      {"app_type": "EVENT", "beneficiary": "self", "partner": str(self.spouse_of(self._uids[id(c)])),
                "policy_id": "1", "event_date": date.today().isoformat(),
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
        e2 = self.create_employee("E012")
        self.post(self.admin, f"/admin/users/{e2}/edit", {"name": "직원", "role": "ADMIN", "is_active": "1"})
        actions = self.audit_actions()
        for expected in ("LOGIN_OK", "LOGIN_FAIL", "PW_CHANGE", "PW_RESET", "USER_CREATE",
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
        for text in ("총 지원가능 금액", "600,000원", "지원받은 금액", "500,000원", "남은 금액", "100,000원"):
            self.assertIn(text, page)
        form = c.get("/apply/new?type=경조사").get_data(as_text=True)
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
        self.assertIn("남은 금액은 100,000원", page)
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

    def test_supplement_resubmit_does_not_count_itself(self):
        c, _ = self.employee_client("L006")
        self.set_limit(500000)
        self.apply_event(c, policy_id=1)                                         # 한도를 꽉 채움
        app_id = self.last_app_id()
        self.post(self.admin, f"/admin/applications/{app_id}/decide",
                  {"decision": "supplement", "reason": "증빙 추가"})
        r = self.post(c, f"/apply/{app_id}/edit",
                      {"app_type": "EVENT", "beneficiary": "self", "partner": str(self.spouse_of(self._uids[id(c)])),
                "policy_id": "1", "event_date": date.today().isoformat(),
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
        r = self.admin.post("/admin/departments", data={"name": "토큰없음"})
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

    def test_all_pages_render(self):
        c, _ = self.employee_client("E024")
        self.apply_event(c)
        app_id = self.last_app_id()
        for url in ("/admin/", "/admin/users", "/admin/users/new", "/admin/users/2/edit", "/admin/departments",
                    "/admin/applications", "/admin/applications?status=all", f"/admin/applications/{app_id}",
                    "/admin/companies", "/admin/policies", "/admin/family", "/admin/family/import/sample.csv", "/admin/reports", "/admin/reports/export.csv",
                    "/admin/audit", "/admin/users/import/sample.csv"):
            self.assertEqual(self.admin.get(url).status_code, 200, url)
        for url in ("/", "/apply/new", f"/apply/{app_id}", "/my/applications", "/password/change", "/regulations"):
            self.assertEqual(c.get(url).status_code, 200, url)


class CompanyTest(Base):
    """여러 회사: 관리자 화면은 회사 탭별로, 직원은 자기 회사 기준만."""

    def add_company(self, name):
        r = self.post(self.admin, "/admin/companies", {"name": name})
        self.assertEqual(r.status_code, 302)
        with self.db() as conn:
            cid = conn.execute("SELECT id FROM company WHERE name=?", (name,)).fetchone()["id"]
            dept = conn.execute("SELECT MIN(id) FROM department WHERE company_id=?", (cid,)).fetchone()[0]
            pol = conn.execute("SELECT MIN(id) FROM event_policy WHERE company_id=?", (cid,)).fetchone()[0]
        return cid, str(dept), pol

    def test_existing_data_belongs_to_first_company(self):
        with self.db() as conn:
            self.assertEqual(conn.execute("SELECT name FROM company").fetchone()[0], "이트너스")
            for table in ("department", "user", "event_policy"):
                self.assertEqual(conn.execute(f"SELECT COUNT(*) FROM {table} WHERE company_id IS NULL")
                                 .fetchone()[0], 0, table)

    def test_application_list_views(self):
        a, _ = self.employee_client("A001", "이트너스직원")
        self.apply_event(a, policy_id=1, event_date=date.today() - timedelta(days=3))
        first = self.last_app_id()
        self.apply_event(a, policy_id=6, beneficiary=self.member_of(self._uids[id(a)], "PARENT"))
        second = self.last_app_id()
        _, sam_dept, sam_pol = self.add_company("삼트너스")
        b, _ = self.employee_client("B001", "삼트너스직원", department_id=sam_dept)
        self.apply_event(b, policy_id=sam_pol)

        html = self.admin.get("/admin/applications").get_data(as_text=True)     # 지금 탭(삼트너스)만
        self.assertIn("B001</span>", html)
        self.assertNotIn("A001</span>", html)

        html = self.admin.get("/admin/applications?group=company").get_data(as_text=True)  # 고객사별 묶음
        self.assertIn("group-row", html)
        self.assertLess(html.index('colspan="9">삼트너스'), html.index('colspan="9">이트너스'))
        self.assertIn("A001</span>", html)

        html = self.admin.get("/admin/applications?scope=all&sort=recent").get_data(as_text=True)
        self.assertLess(html.index(f"<td>{second}</td>"), html.index(f"<td>{first}</td>"))
        html = self.admin.get("/admin/applications?scope=all&sort=submitted").get_data(as_text=True)
        self.assertLess(html.index(f"<td>{first}</td>"), html.index(f"<td>{second}</td>"))
        self.assertEqual(self.admin.get("/admin/applications?sort=x&group=y").status_code, 200)

    def test_admin_tabs_split_by_company(self):
        a, _ = self.employee_client("A001", "이트너스직원")
        self.apply_event(a, policy_id=1)

        _, sam_dept, sam_pol = self.add_company("삼트너스")       # 추가하면 그 회사 탭으로 바뀐다
        b, _ = self.employee_client("B001", "삼트너스직원", department_id=sam_dept)
        self.assertEqual(self.apply_event(b, policy_id=sam_pol).status_code, 302)
        b_app = self.last_app_id()

        page = self.admin.get("/admin/applications").get_data(as_text=True)
        self.assertIn("삼트너스직원 <span", page)
        self.assertNotIn("이트너스직원 <span", page)
        users = self.admin.get("/admin/users").get_data(as_text=True)
        self.assertIn("B001", users)
        self.assertNotIn("A001", users)

        self.admin.get("/admin/company/1")
        page = self.admin.get("/admin/applications").get_data(as_text=True)
        self.assertIn("이트너스직원 <span", page)
        self.assertNotIn("삼트너스직원 <span", page)
        # 다른 회사 신청 상세를 열면 탭이 그 회사로 바뀐다
        self.assertEqual(self.admin.get(f"/admin/applications/{b_app}").status_code, 200)
        self.assertNotIn("이트너스직원 <span", self.admin.get("/admin/applications").get_data(as_text=True))

    def test_employee_sees_only_own_company_policies(self):
        _, sam_dept, sam_pol = self.add_company("삼트너스")
        b, _ = self.employee_client("B002", department_id=sam_dept)
        form = b.get("/apply/new?type=경조사").get_data(as_text=True)
        self.assertIn(f'value="{sam_pol}"', form)
        self.assertNotIn('value="1" data-amount', form)
        self.assertEqual(self.apply_event(b, policy_id=1).status_code, 400)   # 이트너스 기준으로는 신청 불가

    def test_limit_and_policies_are_per_company(self):
        _, _, sam_pol = self.add_company("삼트너스")
        self.post(self.admin, "/admin/settings/event-limit", {"limit": "700000"})
        self.post(self.admin, f"/admin/policies/{sam_pol}/update",
                  {"amount": "450000", "required_docs": "청첩장", "is_active": "1"})
        self.assertIn('value="700000"', self.admin.get("/admin/policies").get_data(as_text=True))
        self.admin.get("/admin/company/1")
        page = self.admin.get("/admin/policies").get_data(as_text=True)
        self.assertIn('value="1000000"', page)
        self.assertNotIn('value="450000"', page)
        # 지금 탭이 아닌 회사의 기준은 고칠 수 없다
        r = self.post(self.admin, f"/admin/policies/{sam_pol}/update",
                      {"amount": "1", "required_docs": "", "is_active": "1"})
        self.assertEqual(r.status_code, 404)

    def test_same_department_name_in_two_companies(self):
        self.add_company("삼트너스")                                # 기본 부서명이 이트너스와 같다
        with self.db() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM department WHERE name='개발팀'").fetchone()[0], 2)
        self.post(self.admin, "/admin/companies", {"name": "삼트너스"})   # 같은 이름은 거절
        with self.db() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM company").fetchone()[0], 2)


class GuideTest(Base):
    """신청 전 자가 점검 안내, 관리자 검토 도우미, 개인정보 가리기."""

    def test_mask_personal(self):
        from welfare.guide import mask_personal
        text, masked = mask_personal("주민번호 900101-1234567, 연락처 010-1234-5678, 날짜 20261128")
        self.assertTrue(masked)
        self.assertIn("900101-1******", text)
        self.assertIn("010-****-5678", text)
        self.assertIn("20261128", text)               # 날짜는 그대로
        self.assertEqual(mask_personal("본인 결혼(2026-11-28)"), ("본인 결혼(2026-11-28)", False))

    def test_guide_page_and_self_check(self):
        c, _ = self.employee_client("G001")
        page = c.get("/guide").get_data(as_text=True)
        for word in ("주민번호 미마스킹", "필수서류 누락", "신청 기한 초과", "개인정보 보호"):
            self.assertIn(word, page)
        form = c.get("/apply/new?type=경조사").get_data(as_text=True)
        self.assertIn("제출 전 자가 점검", form)
        self.assertEqual(form.count('class="self-check-item"'), 8)

    def test_personal_numbers_masked_when_saved(self):
        c, uid = self.employee_client("G002")
        data = {"app_type": "EVENT", "beneficiary": "self", "partner": str(self.spouse_of(self._uids[id(c)])),
                "policy_id": "1", "event_date": date.today().isoformat(),
                "reason": "본인 결혼, 주민번호 900101-1234567", "action": "submit",
                "files": [(io.BytesIO(PDF), "청첩장.pdf")]}
        self.assertEqual(self.post(c, "/apply/new", data, content_type="multipart/form-data").status_code, 302)
        app_id = self.last_app_id()
        self.post(self.admin, f"/admin/applications/{app_id}/decide",
                  {"decision": "supplement", "reason": "연락처 010-9876-5432로 문의"})
        with self.db() as conn:
            row = conn.execute("SELECT reason, reject_reason FROM application WHERE id=?", (app_id,)).fetchone()
        self.assertNotIn("1234567", row["reason"])
        self.assertIn("900101-1******", row["reason"])
        self.assertIn("010-****-5432", row["reject_reason"])

    def test_review_draft_without_personal_info(self):
        c, _ = self.employee_client("G003", "검토대상자")
        self.apply_event(c)
        app_id = self.last_app_id()
        page = self.admin.get(f"/admin/applications/{app_id}").get_data(as_text=True)
        self.assertIn("검토 도우미", page)
        self.assertIn("추천: 승인", page)
        draft = page.split('id="draft-text"', 1)[1].split("</textarea>", 1)[0]
        self.assertIn("승인되었습니다", draft)
        self.assertNotIn("검토대상자", draft)
        self.assertNotIn("G003", draft)

        # 같은 경조사를 한 번 더 내면 중복 → 반려 초안
        with self.db() as conn:
            conn.execute("UPDATE application SET status='APPROVED' WHERE id=?", (app_id,))
            conn.execute("INSERT INTO application (user_id, app_type, policy_id, event_date, amount, reason, status,"
                         " created_at, submitted_at) SELECT user_id, app_type, policy_id, event_date, amount, reason,"
                         " 'SUBMITTED', created_at, submitted_at FROM application WHERE id=?", (app_id,))
            conn.commit()
        page = self.admin.get(f"/admin/applications/{self.last_app_id()}").get_data(as_text=True)
        self.assertIn("추천: 반려", page)
        self.assertIn("중복 지원할 수 없습니다", page)


if __name__ == "__main__":
    unittest.main()


class RegulationTest(Base):
    """회사별 규정: 관계 코드 규정표, 규정 원문(PDF), 직원 화면 안내."""

    def test_parse_old_targets(self):
        from welfare.regulations import join_codes, parse_target, relations_label
        self.assertEqual(parse_target("부모·배우자"), ["PARENT", "SPOUSE"])
        self.assertEqual(parse_target("배우자 부모"), ["SPOUSE_PARENT"])
        self.assertEqual(parse_target("조부모·형제자매"), ["GRANDPARENT", "SIBLING"])
        self.assertEqual(parse_target("알수없음"), [])
        self.assertEqual(join_codes(["SPOUSE", "SELF", "XX"]), "SELF,SPOUSE")
        self.assertEqual(relations_label("SELF,SPOUSE"), "본인·배우자")

    def test_default_policies_get_relation_codes(self):
        with self.db() as conn:
            rows = {r["target"]: r["relations"] for r in conn.execute("SELECT target, relations FROM event_policy")}
        self.assertEqual(rows["본인"], "SELF")
        self.assertEqual(rows["부모·배우자"], "SPOUSE,PARENT")
        self.assertNotIn(None, rows.values())

    def test_admin_adds_and_edits_rule(self):
        r = self.post(self.admin, "/admin/policies",
                      {"category": "조의", "relations": ["UNCLE_AUNT", "MATERNAL_UNCLE_AUNT"], "amount": "100000",
                       "max_count": "1", "min_tenure_months": "6", "article_ref": "경조금 규정 제5조 3항",
                       "required_docs": "부고장"})
        self.assertEqual(r.status_code, 302)
        with self.db() as conn:
            p = conn.execute("SELECT * FROM event_policy ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual(p["relations"], "UNCLE_AUNT,MATERNAL_UNCLE_AUNT")
        self.assertEqual(p["target"], "숙부·고모(친가)·외숙부·이모(외가)")
        self.assertEqual((p["max_count"], p["min_tenure_months"]), (1, 6))
        page = self.admin.get("/admin/policies").get_data(as_text=True)
        self.assertIn("경조금 규정 제5조 3항", page)
        self.assertIn("같은 대상자 기준 1회까지", page)

        # 관계를 하나도 고르지 않으면 저장하지 않는다
        self.post(self.admin, f"/admin/policies/{p['id']}/update",
                  {"full": "1", "category": "조의", "amount": "100000", "is_active": "1"})
        # 전체 수정
        self.post(self.admin, f"/admin/policies/{p['id']}/update",
                  {"full": "1", "category": "조의", "relations": ["SPOUSE_UNCLE_AUNT"], "amount": "50000",
                   "is_active": "1"})
        with self.db() as conn:
            p2 = conn.execute("SELECT * FROM event_policy WHERE id=?", (p["id"],)).fetchone()
        self.assertEqual((p2["relations"], p2["amount"], p2["max_count"]), ("SPOUSE_UNCLE_AUNT", 50000, None))

    def test_regulation_doc_upload_and_view(self):
        r = self.post(self.admin, "/admin/regulations/upload",
                      {"title": "경조금 지급규정", "version": "2026 개정", "effective_date": "2026-01-01",
                       "file": (io.BytesIO(PNG), "규정.png")}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 302)
        with self.db() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM regulation_doc").fetchone()[0], 0)  # PDF만
        for _ in range(2):
            self.post(self.admin, "/admin/regulations/upload",
                      {"title": "경조금 지급규정", "file": (io.BytesIO(PDF), "규정.pdf")},
                      content_type="multipart/form-data")
        with self.db() as conn:
            docs = conn.execute("SELECT id, is_current FROM regulation_doc ORDER BY id").fetchall()
        self.assertEqual([d["is_current"] for d in docs], [0, 1])       # 새 판만 '현재 규정'
        cur = docs[-1]["id"]

        c, _ = self.employee_client("R001")
        for url in ("/regulations", "/apply/new?type=경조사"):
            page = c.get(url).get_data(as_text=True)
            self.assertIn(f"/regulations/doc/{cur}", page)
            self.assertIn("본인·배우자", page)
        res = c.get(f"/regulations/doc/{cur}")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data, PDF)
        self.assertTrue(res.headers["Content-Disposition"].startswith("inline"))

        # 다른 회사 직원은 볼 수 없다
        self.post(self.admin, "/admin/companies", {"name": "삼트너스"})
        with self.db() as conn:
            dept = conn.execute("SELECT MIN(d.id) FROM department d JOIN company c ON c.id=d.company_id "
                                "WHERE c.name='삼트너스'").fetchone()[0]
        b, _ = self.employee_client("R002", department_id=str(dept))
        self.assertEqual(b.get(f"/regulations/doc/{cur}").status_code, 403)
        self.assertNotIn(f"/regulations/doc/{cur}", b.get("/regulations").get_data(as_text=True))


class FamilyTest(Base):
    """가족관계 등록부: CSV·직접 등록, 신청 시 대상자 선택, 지급 이력."""

    def import_csv(self, text, replace=False):
        data = {"csv_file": (io.BytesIO(text.encode("utf-8-sig")), "family.csv")}
        if replace:
            data["replace"] = "1"
        return self.post(self.admin, "/admin/family/import", data, content_type="multipart/form-data")

    def members(self):
        with self.db() as conn:
            return conn.execute("SELECT * FROM family_member ORDER BY id").fetchall()

    def test_csv_import_and_update(self):
        self.create_employee("F001", "김직원")
        r = self.import_csv("사번,관계,이름,생년월일,인사번호\n"
                            "F001,배우자,이하나,1992-05-01,H-1\n"
                            "F001,배우자 부모,이부친,1960-02-03,\n"
                            "F001,외삼촌,이삼촌,,\n"           # 모르는 관계
                            "X999,부모,누구,,\n"               # 없는 사번
                            "F001,SIBLING,김동생,1999-13-01,\n")   # 날짜 오류
        self.assertEqual(r.status_code, 302)
        rows = self.members()
        self.assertEqual([(m["relation"], m["name"]) for m in rows],
                         [("SPOUSE", "이하나"), ("SPOUSE_PARENT", "이부친")])
        self.assertEqual(rows[0]["source"], "CSV")
        # 인사번호가 같으면 같은 사람으로 보고 갱신, 다시 올려도 늘어나지 않는다
        self.import_csv("사번,관계,이름,생년월일,인사번호\nF001,배우자,이하나,1992-05-02,H-1\n")
        rows = self.members()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["birth_date"], "1992-05-02")
        # 바꾸기: 파일에 없는 가족은 해제(삭제 아님)
        self.import_csv("사번,관계,이름,생년월일,인사번호\nF001,배우자,이하나,1992-05-02,H-1\n", replace=True)
        self.assertEqual([m["is_active"] for m in self.members()], [1, 0])
        self.assertIn("FAMILY_IMPORT", self.audit_actions())

    def test_manual_add_and_other_company_isolated(self):
        self.create_employee("F002")
        r = self.post(self.admin, "/admin/family",
                      {"emp_no": "F002", "relation": "PARENT", "name": "박부모", "birth_date": "1965-01-01"})
        self.assertEqual(r.status_code, 302)
        page = self.admin.get("/admin/family").get_data(as_text=True)
        self.assertIn("박부모", page)
        self.assertIn("1965년생", page)
        self.assertNotIn("1965-01-01", page)              # 목록에는 생년만
        self.post(self.admin, "/admin/companies", {"name": "삼트너스"})
        self.assertNotIn("박부모", self.admin.get("/admin/family").get_data(as_text=True))
        mid = self.members()[0]["id"]
        self.assertEqual(self.post(self.admin, f"/admin/family/{mid}/toggle").status_code, 404)
        r = self.post(self.admin, "/admin/family/sync")      # 인사시스템 미연동
        self.assertEqual(r.status_code, 302)

    def test_apply_with_family_member(self):
        c, uid = self.employee_client("F003")
        self.post(self.admin, "/admin/family", {"emp_no": "F003", "relation": "PARENT", "name": "최부모"})
        other, _ = self.employee_client("F004")
        self.post(self.admin, "/admin/family", {"emp_no": "F004", "relation": "PARENT", "name": "남의부모"})
        mine, theirs = [m["id"] for m in self.members()]

        form = c.get("/apply/new?type=경조사").get_data(as_text=True)
        self.assertIn("최부모", form)
        self.assertNotIn("남의부모", form)
        # 대상자를 고르지 않거나 남의 가족을 고르면 제출할 수 없다
        self.assertEqual(self.apply_event(c, policy_id=4, beneficiary="").status_code, 400)
        self.assertEqual(self.apply_event(c, policy_id=4, beneficiary=theirs).status_code, 400)
        # 임시저장은 대상자 없이도 된다
        self.assertEqual(self.apply_event(c, policy_id=4, beneficiary="", action="draft",
                                          event_date=date.today() - timedelta(days=3)).status_code, 302)

        self.assertEqual(self.apply_event(c, policy_id=4, beneficiary=mine).status_code, 302)
        app_id = self.last_app_id()
        with self.db() as conn:
            a = conn.execute("SELECT beneficiary_id, beneficiary_relation FROM application WHERE id=?",
                             (app_id,)).fetchone()
        self.assertEqual((a["beneficiary_id"], a["beneficiary_relation"]), (mine, "PARENT"))
        self.assertIn("부모 · 최부모", self.admin.get(f"/admin/applications/{app_id}").get_data(as_text=True))
        self.assertIn("부모 · 최부모", c.get(f"/apply/{app_id}").get_data(as_text=True))

        # 승인하면 가족관계 화면에 지급 이력이 보인다
        self.post(self.admin, f"/admin/applications/{app_id}/decide", {"decision": "approve"})
        self.assertIn("승인 1건 · 500,000원", self.admin.get("/admin/family").get_data(as_text=True))

    def test_self_beneficiary_saved(self):
        c, _ = self.employee_client("F005")
        self.assertEqual(self.apply_event(c, policy_id=1).status_code, 302)
        with self.db() as conn:
            rel = conn.execute("SELECT beneficiary_relation FROM application ORDER BY id DESC").fetchone()[0]
        self.assertEqual(rel, "SELF")


class EligibilityTest(Base):
    """규정 점검: 지원 대상 관계, 혼인 상대 중복(재혼), 최대 횟수, 근속, 승인 차단, 다른 직원 신청."""

    def add_rule(self, category, relations, amount="100000", **extra):
        data = {"category": category, "relations": relations, "amount": amount,
                "article_ref": "경조금 규정 제5조"}
        data.update(extra)
        self.post(self.admin, "/admin/policies", data)
        with self.db() as conn:
            return conn.execute("SELECT MAX(id) FROM event_policy").fetchone()[0]

    def check(self, client, **params):
        return client.get("/apply/check", query_string=params).get_json()

    def test_relation_not_covered_is_blocked(self):
        rule = self.add_rule("조의(방계)", ["UNCLE_AUNT"])
        c, uid = self.employee_client("L001")
        uncle = self.member_of(uid, "UNCLE_AUNT", "숙부")
        wife_uncle = self.member_of(uid, "SPOUSE_UNCLE_AUNT", "배우자숙부")
        data = self.check(c, policy_id=rule, beneficiary=wife_uncle, event_date=date.today().isoformat())
        self.assertTrue(data["blocked"])
        bad = [r for r in data["results"] if r["state"] == "block"][0]
        self.assertIn("규정상 '조의(방계)' 지원 대상이 아닙니다", bad["detail"])
        self.assertEqual(bad["article"], "경조금 규정 제5조")
        r = self.apply_event(c, policy_id=rule, beneficiary=wife_uncle)
        self.assertEqual(r.status_code, 400)
        self.assertIn("지원 대상이 아닙니다", r.get_data(as_text=True))
        # 임시저장은 된다 (제출할 때만 막는다)
        self.assertEqual(self.apply_event(c, policy_id=rule, beneficiary=wife_uncle, action="draft").status_code, 302)
        self.assertFalse(self.check(c, policy_id=rule, beneficiary=uncle)["blocked"])
        self.assertEqual(self.apply_event(c, policy_id=rule, beneficiary=uncle,
                                          event_date=date.today() - timedelta(days=1)).status_code, 302)

    def test_marriage_needs_partner_and_same_spouse_is_duplicate(self):
        c, uid = self.employee_client("L002")
        spouse = self.member_of(uid, "SPOUSE", "이하나")
        data = self.check(c, policy_id=1, beneficiary="self")
        self.assertTrue(data["needs_partner"])
        self.assertTrue(data["blocked"])                                     # 혼인 상대를 안 골랐다
        self.assertEqual(self.apply_event(c, policy_id=1, beneficiary="self", partner="").status_code, 400)

        self.assertEqual(self.apply_event(c, policy_id=1, beneficiary="self", partner=spouse).status_code, 302)
        first = self.last_app_id()
        self.post(self.admin, f"/admin/applications/{first}/decide", {"decision": "approve"})
        # 같은 배우자와의 결혼으로 다시 신청 → 중복
        r = self.apply_event(c, policy_id=1, beneficiary="self", partner=spouse,
                             event_date=date.today() - timedelta(days=5))
        self.assertEqual(r.status_code, 400)
        self.assertIn("같은 배우자와의 결혼으로 이미", r.get_data(as_text=True))
        # 다른 배우자(재혼) → 신청 가능, 담당자 확인 항목으로 표시
        with self.db() as conn:
            conn.execute("UPDATE family_member SET is_active=0 WHERE id=?", (spouse,))
            conn.commit()
        new_spouse = self.member_of(uid, "SPOUSE_NEW", "박둘")   # 관계 코드는 아래에서 SPOUSE로
        with self.db() as conn:
            conn.execute("UPDATE family_member SET relation='SPOUSE' WHERE id=?", (new_spouse,))
            conn.commit()
        self.assertEqual(self.apply_event(c, policy_id=1, beneficiary="self", partner=new_spouse,
                                          event_date=date.today() - timedelta(days=5)).status_code, 302)
        page = self.admin.get(f"/admin/applications/{self.last_app_id()}").get_data(as_text=True)
        self.assertIn("다른 배우자와의 결혼 지원 이력", page)
        self.assertIn("혼인 상대", page)

    def test_max_count_per_beneficiary(self):
        rule = self.add_rule("회갑", ["PARENT"], max_count="1")
        c, uid = self.employee_client("L003")
        father = self.member_of(uid, "PARENT", "아버지")
        self.assertEqual(self.apply_event(c, policy_id=rule, beneficiary=father).status_code, 302)
        r = self.apply_event(c, policy_id=rule, beneficiary=father, event_date=date.today() - timedelta(days=2))
        self.assertEqual(r.status_code, 400)
        self.assertIn("1회까지", r.get_data(as_text=True))
        with self.db() as conn:
            mother = conn.execute("INSERT INTO family_member (company_id, user_id, relation, name) "
                                  "VALUES (1, ?, 'PARENT', '어머니')", (uid,)).lastrowid
            conn.commit()
        self.assertEqual(self.apply_event(c, policy_id=rule, beneficiary=mother,
                                          event_date=date.today() - timedelta(days=2)).status_code, 302)

    def test_tenure_condition(self):
        rule = self.add_rule("출산(근속)", ["SELF"], min_tenure_months="12")
        c, uid = self.employee_client("L004")
        with self.db() as conn:
            conn.execute("UPDATE user SET hire_date=? WHERE id=?",
                         ((date.today() - timedelta(days=60)).isoformat(), uid))
            conn.commit()
        r = self.apply_event(c, policy_id=rule, beneficiary="self")
        self.assertEqual(r.status_code, 400)
        self.assertIn("근속 12개월 이상", r.get_data(as_text=True))
        with self.db() as conn:
            conn.execute("UPDATE user SET hire_date='2020-01-01' WHERE id=?", (uid,))
            conn.commit()
        self.assertEqual(self.apply_event(c, policy_id=rule, beneficiary="self").status_code, 302)

    def test_admin_cannot_approve_blocked(self):
        c, uid = self.employee_client("L005")
        parent = self.member_of(uid, "PARENT", "부모")
        self.assertEqual(self.apply_event(c, policy_id=4, beneficiary=parent).status_code, 302)      # 조의 부모
        app_id = self.last_app_id()
        # 신청 뒤 규정이 바뀌어 부모가 빠졌다
        self.post(self.admin, "/admin/policies/4/update",
                  {"full": "1", "category": "조의", "relations": ["SPOUSE"], "amount": "500000", "is_active": "1"})
        page = self.admin.get(f"/admin/applications/{app_id}").get_data(as_text=True)
        self.assertIn("규정 점검", page)
        self.assertIn("지원 불가", page)
        self.post(self.admin, f"/admin/applications/{app_id}/decide", {"decision": "approve"})
        with self.db() as conn:
            self.assertEqual(conn.execute("SELECT status FROM application WHERE id=?", (app_id,)).fetchone()[0],
                             "SUBMITTED")
        self.assertEqual(self.balance(uid), 0)

    def test_same_person_claimed_by_other_employee(self):
        a, a_uid = self.employee_client("L006", "형")
        b, b_uid = self.employee_client("L007", "동생")
        for uid in (a_uid, b_uid):
            with self.db() as conn:
                conn.execute("INSERT INTO family_member (company_id, user_id, relation, name, birth_date) "
                             "VALUES (1, ?, 'PARENT', '김부모', '1955-03-03')", (uid,))
                conn.commit()
        self.assertEqual(self.apply_event(a, policy_id=4).status_code, 302)
        self.assertEqual(self.apply_event(b, policy_id=4).status_code, 302)
        page = self.admin.get(f"/admin/applications/{self.last_app_id()}").get_data(as_text=True)
        self.assertIn("다른 직원의 같은 경조 신청이 있습니다: L006", page)
        # 직원 화면 미리 점검에는 다른 직원 정보가 나오지 않는다
        with self.db() as conn:
            mid = conn.execute("SELECT id FROM family_member WHERE user_id=?", (b_uid,)).fetchone()[0]
        text = str(self.check(b, policy_id=4, beneficiary=mid))
        self.assertNotIn("L006", text)


class EvidenceTest(Base):
    """증빙 보기 전용: OCR 자동 반송(가린 사본만 보관), 처리 후 원본 삭제, 내려받기 없음."""

    def setUp(self):
        super().setUp()
        from welfare.ocr import ScanResult

        def fake_ocr(data, mime, name):
            if "error" in name:
                raise RuntimeError("OCR 장애")
            if "unmasked" in name:
                return ScanResult(True, masked_preview=PNG)
            return ScanResult(False)
        self.app.config["OCR_SCANNER"] = fake_ocr

    def stored_files(self):
        root = self.app.config["UPLOAD_DIR"]
        return sorted(str(p.relative_to(root)).replace("\\", "/") for p in Path(root).rglob("*") if p.is_file())

    def test_unmasked_rrn_is_auto_returned_and_original_not_stored(self):
        c, uid = self.employee_client("V001")
        r = self.apply_event(c, files=[(io.BytesIO(PNG), "unmasked.png"), (io.BytesIO(PDF), "ok.pdf")])
        self.assertEqual(r.status_code, 302)
        app_id = self.last_app_id()
        with self.db() as conn:
            app = conn.execute("SELECT status, reject_reason FROM application WHERE id=?", (app_id,)).fetchone()
            atts = conn.execute("SELECT original_name, ocr_status FROM attachment").fetchall()
            rf = conn.execute("SELECT * FROM returned_file").fetchone()
        self.assertEqual(app["status"], "SUPPLEMENT")
        self.assertIn("[자동 반송] unmasked.png", app["reject_reason"])
        self.assertEqual([(a["original_name"], a["ocr_status"]) for a in atts], [("ok.pdf", "CLEAN")])
        self.assertEqual(rf["original_name"], "unmasked.png")
        self.assertIsNone(rf["created_by"])
        # 저장소에는 정상 파일과 가린 사본만 있다 (원본 없음)
        files = self.stored_files()
        self.assertEqual(len(files), 2)
        self.assertTrue(any(f.startswith("returned/") for f in files))
        self.assertIn("APP_AUTO_RETURN", self.audit_actions())

        page = c.get(f"/apply/{app_id}").get_data(as_text=True)
        self.assertIn("반송된 서류", page)
        self.assertIn("가린 사본", page)
        self.assertIn(f"/returned/{rf['id']}", c.get("/my/applications?tab=returned").get_data(as_text=True))
        res = c.get(f"/returned/{rf['id']}")
        self.assertEqual((res.status_code, res.data), (200, PNG))
        self.assertEqual(res.headers["Content-Disposition"], "inline")
        other, _ = self.employee_client("V002")
        self.assertEqual(other.get(f"/returned/{rf['id']}").status_code, 403)
        self.assertEqual(self.admin.get(f"/returned/{rf['id']}").status_code, 200)

        # 가린 서류로 다시 올리면 정상 제출
        r = self.post(c, f"/apply/{app_id}/edit",
                      {"app_type": "EVENT", "beneficiary": "self", "partner": str(self.spouse_of(uid)),
                       "policy_id": "1", "event_date": date.today().isoformat(), "action": "submit",
                       "files": [(io.BytesIO(PNG), "masked.png")]}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 302)
        with self.db() as conn:
            self.assertEqual(conn.execute("SELECT status FROM application WHERE id=?", (app_id,)).fetchone()[0],
                             "SUBMITTED")

    def test_draft_with_unmasked_file_keeps_draft_but_not_file(self):
        c, _ = self.employee_client("V003")
        self.assertEqual(self.apply_event(c, files=[(io.BytesIO(PNG), "unmasked.png")], action="draft").status_code, 302)
        with self.db() as conn:
            self.assertEqual(conn.execute("SELECT status FROM application").fetchone()[0], "DRAFT")
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM attachment").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM returned_file").fetchone()[0], 1)

    def test_ocr_failure_falls_back_to_manual(self):
        c, _ = self.employee_client("V004")
        self.assertEqual(self.apply_event(c, files=[(io.BytesIO(PDF), "error.pdf")]).status_code, 302)
        with self.db() as conn:
            a = conn.execute("SELECT status FROM application").fetchone()
            att = conn.execute("SELECT ocr_status FROM attachment").fetchone()
        self.assertEqual((a["status"], att["ocr_status"]), ("SUBMITTED", None))

    def test_view_only_and_deleted_after_decision(self):
        c, _ = self.employee_client("V005")
        self.apply_event(c)                                  # 결혼(본인)
        approved = self.last_app_id()
        self.apply_event(c, policy_id=6)                     # 회갑(부모)
        rejected = self.last_app_id()
        self.apply_event(c, policy_id=4)                     # 조의
        canceled = self.last_app_id()
        with self.db() as conn:
            att = {r["application_id"]: r["id"] for r in conn.execute("SELECT id, application_id FROM attachment")}
        res = c.get(f"/files/{att[approved]}?dl=1")          # 내려받기 요청도 보기로만
        self.assertEqual(res.headers["Content-Disposition"], "inline")
        self.assertIn("no-store", res.headers["Cache-Control"])
        self.assertNotIn("내려받기", c.get(f"/apply/{approved}").get_data(as_text=True))
        self.assertIn("자동 판독 통과", self.admin.get(f"/admin/applications/{approved}").get_data(as_text=True))

        self.post(self.admin, f"/admin/applications/{approved}/decide", {"decision": "approve"})
        self.post(self.admin, f"/admin/applications/{rejected}/decide", {"decision": "reject", "reason": "기준 미충족"})
        self.post(c, f"/apply/{canceled}/cancel")
        self.assertEqual(self.stored_files(), [])
        for app_id in (approved, rejected, canceled):
            self.assertEqual(c.get(f"/files/{att[app_id]}").status_code, 404)
            self.assertIn("원본을 삭제했습니다", c.get(f"/apply/{app_id}").get_data(as_text=True))

    def test_admin_purges_file_with_personal_info(self):
        self.app.config["OCR_SCANNER"] = None               # OCR 미연결: 담당자가 직접 확인
        c, _ = self.employee_client("V006")
        self.apply_event(c)
        app_id = self.last_app_id()
        with self.db() as conn:
            att_id = conn.execute("SELECT id FROM attachment").fetchone()[0]
        page = self.admin.get(f"/admin/applications/{app_id}").get_data(as_text=True)
        self.assertIn("미연결(직접 확인)", page)
        self.post(self.admin, f"/admin/applications/{app_id}/files/{att_id}/purge", {})
        self.assertEqual(self.stored_files(), [])
        with self.db() as conn:
            rf = conn.execute("SELECT * FROM returned_file").fetchone()
        self.assertIsNone(rf["preview_path"])
        self.assertIn("담당자가 파일을 삭제했습니다", c.get(f"/apply/{app_id}").get_data(as_text=True))
        self.assertIn("FILE_PURGE", self.audit_actions())


class FaqTest(Base):
    """하단 자주 묻는 질문: 키워드 FAQ가 기본, AI는 개인정보를 가린 질문과 규정표만 받는다."""

    def ask(self, client, q):
        return client.post("/faq/ask", json={"question": q}, headers={"X-CSRF-Token": self.token(client)})

    def test_keyword_answer_without_ai(self):
        client = self.app.test_client()          # 로그인 전에도 FAQ는 쓸 수 있다
        client.get("/login")
        data = self.ask(client, "주민등록번호 가려야 하나요?").get_json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["source"], "faq")
        self.assertIn("뒷자리", data["answer"])
        self.assertNotIn("faq-bot", client.get("/login").get_data(as_text=True))   # 로그인 화면에는 FAQ를 두지 않는다
        self.assertFalse(client.get("/faq/suggest").get_json()["ai"])

    def test_csrf_required(self):
        client = self.app.test_client()
        self.assertEqual(client.post("/faq/ask", json={"question": "결혼"}).status_code, 400)

    def test_ai_gets_masked_question_and_rules_only(self):
        from welfare import faq
        client, _ = self.employee_client("F001", "홍길동")
        sent = {}

        def fake(question, company_id):
            sent["q"], sent["rules"] = question, faq._rules_text(company_id)
            return "규정표 기준 답변"
        orig = faq.ai_enabled, faq.ai_answer
        faq.ai_enabled, faq.ai_answer = (lambda: True), fake
        try:
            data = self.ask(client, "제 번호 900101-1234567 인데 결혼 축하금 얼마예요?").get_json()
        finally:
            faq.ai_enabled, faq.ai_answer = orig
        self.assertEqual((data["source"], data["answer"], data["masked"]), ("ai", "규정표 기준 답변", True))
        self.assertNotIn("1234567", sent["q"])
        self.assertIn("결혼", sent["rules"])
        self.assertNotIn("홍길동", sent["q"] + sent["rules"])


class BenefitTypeTest(Base):
    """경조사만이 아니라 복리후생 여러 종류: 종류 고르기, 실비(한도 안 실제 금액), 관리자 규정 추가."""

    def policy_id(self, category):
        with self.db() as conn:
            return conn.execute("SELECT id FROM event_policy WHERE category=? ORDER BY id", (category,)).fetchone()[0]

    def test_choose_page_lists_benefit_types(self):
        c, _ = self.employee_client("B101")
        page = c.get("/apply/new").get_data(as_text=True)
        for name in ("경조사", "학자금", "의료비", "자기계발", "건강검진"):
            self.assertIn(f"benefit-name\">{name}<", page)
        form = c.get("/apply/new?type=학자금").get_data(as_text=True)
        self.assertIn("자녀 대학 등록금", form)
        self.assertNotIn("결혼 - 본인", form)
        self.assertIn("복리후생 지원", form)
        self.assertNotIn("경조사 지원 관리", c.get("/").get_data(as_text=True))

    def test_actual_amount_within_cap(self):
        c, uid = self.employee_client("B102")
        pid = self.policy_id("교육·도서비")                       # 자기계발 · 실비 한도 300,000
        data = {"app_type": "EVENT", "benefit_type": "자기계발", "beneficiary": "self", "partner": "",
                "policy_id": str(pid), "event_date": date.today().isoformat(), "reason": "자격증 수강료",
                "action": "submit"}
        r = self.post(c, "/apply/new", dict(data, amount="350000", files=[(io.BytesIO(PDF), "영수증.pdf")]),
                      content_type="multipart/form-data")
        self.assertEqual(r.status_code, 400)
        self.assertIn("300,000원까지", r.get_data(as_text=True))
        r = self.post(c, "/apply/new", dict(data, amount="128000", files=[(io.BytesIO(PDF), "영수증.pdf")]),
                      content_type="multipart/form-data")
        self.assertEqual(r.status_code, 302)
        with self.db() as conn:
            a = conn.execute("SELECT amount FROM application WHERE id=?", (self.last_app_id(),)).fetchone()
        self.assertEqual(a["amount"], 128000)
        self.assertIn("자기계발 · 교육·도서비", self.admin.get("/admin/applications").get_data(as_text=True))

    def test_admin_adds_benefit_rule(self):
        r = self.post(self.admin, "/admin/policies",
                      {"benefit_type": "주거·생활", "category": "이사비", "amount_mode": "ACTUAL", "amount": "500000",
                       "relations": "SELF", "required_docs": "이사 영수증"})
        self.assertEqual(r.status_code, 302)
        page = self.admin.get("/admin/policies").get_data(as_text=True)
        self.assertIn("주거·생활", page)
        self.assertIn("실비 · 한도 500,000원", page)
        c, _ = self.employee_client("B103")
        self.assertIn("이사비", c.get("/apply/new?type=주거·생활").get_data(as_text=True))


class ReturnAndNoticeTest(Base):
    """반송 이력·재제출 표시, 같은 내용 중복 접수 차단, 접수 완료 문구, 담당자 연락처."""

    def test_submit_message_names_the_application(self):
        c, _ = self.employee_client("N001")
        r = self.apply_event(c, policy_id=1)
        self.assertEqual(r.status_code, 302)
        page = c.get(r.headers["Location"]).get_data(as_text=True)
        self.assertIn("신청 접수가 완료되었습니다", page)
        self.assertRegex(page, r"\S+\([^)]*\) 신청 접수가 완료되었습니다")

    def test_same_application_in_progress_is_blocked(self):
        c, _ = self.employee_client("N002")
        self.apply_event(c, policy_id=1, event_date=date.today() - timedelta(days=3))
        first = self.last_app_id()
        r = self.apply_event(c, policy_id=1, event_date=date.today() - timedelta(days=1))
        self.assertEqual(r.status_code, 400)
        self.assertIn("이미 접수되어 처리 중", r.get_data(as_text=True))
        self.assertIn(f"신청번호 {first}", r.get_data(as_text=True))

    def test_returned_application_shown_to_employee_and_admin(self):
        c, _ = self.employee_client("N003")
        self.apply_event(c, policy_id=1)
        app_id = self.last_app_id()
        self.post(self.admin, f"/admin/applications/{app_id}/decide",
                  {"decision": "supplement", "reason": "혼인관계증명서를 추가해 주세요"})
        home = c.get("/").get_data(as_text=True)
        self.assertIn("반송된 신청이 1건 있습니다", home)
        self.assertIn("혼인관계증명서를 추가해 주세요", home)
        r = self.post(c, f"/apply/{app_id}/edit",
                      {"app_type": "EVENT", "beneficiary": "self", "partner": str(self.spouse_of(self._uids[id(c)])),
                       "policy_id": "1", "event_date": date.today().isoformat(),
                       "action": "submit", "files": [(io.BytesIO(PDF), "추가.pdf")]},
                      content_type="multipart/form-data")
        self.assertEqual(r.status_code, 302)
        self.assertNotIn("반송된 신청이", c.get("/").get_data(as_text=True))
        listing = self.admin.get("/admin/applications").get_data(as_text=True)
        self.assertIn("재제출 · 반송 1회", listing)
        self.assertIn("신청 진행 단계", listing)
        detail = self.admin.get(f"/admin/applications/{app_id}").get_data(as_text=True)
        self.assertIn("반송됐다가 다시 제출된 신청입니다", detail)
        self.assertIn("혼인관계증명서를 추가해 주세요", detail)

    def test_hr_contact_shown_next_to_faq(self):
        c, _ = self.employee_client("N004")
        with self.db() as conn:
            cid = conn.execute("SELECT company_id FROM user WHERE emp_no='N004'").fetchone()[0]
        self.post(self.admin, f"/admin/companies/{cid}/contact",
                  {"contact_name": "김복지 매니저", "contact_phone": "02-1234-5678"})
        page = c.get("/").get_data(as_text=True)
        self.assertIn("김복지 매니저", page)
        self.assertIn("02-1234-5678", page)
        self.post(self.admin, f"/admin/companies/{cid}/contact", {"contact_name": "x", "contact_phone": "abc"})
        self.assertIn("02-1234-5678", c.get("/").get_data(as_text=True))


class DemoFeatureTest(Base):
    """시연 기능: 시연용 주민번호 판독기(관리자가 켬), AI 없이 규정표로 답하는 FAQ."""

    def ask(self, client, q):
        return client.post("/faq/ask", json={"question": q}, headers={"X-CSRF-Token": self.token(client)})

    def test_demo_ocr_auto_returns_pdf_with_visible_rrn(self):
        root = Path(__file__).resolve().parents[1] / "static" / "demo"
        visible, masked = (root / "sample_rrn_visible.pdf").read_bytes(), (root / "sample_rrn_masked.pdf").read_bytes()
        self.app.config["OCR_SCANNER"] = None
        c, _ = self.employee_client("D001")
        # 꺼져 있으면 그대로 접수 (담당자가 눈으로 확인)
        self.apply_event(c, files=[(io.BytesIO(visible), "가족관계.pdf")])
        with self.db() as conn:
            self.assertEqual(conn.execute("SELECT status FROM application WHERE id=?",
                                          (self.last_app_id(),)).fetchone()[0], "SUBMITTED")
        self.post(c, f"/apply/{self.last_app_id()}/cancel")
        self.post(self.admin, "/admin/settings/demo-ocr", {"on": "1"})
        self.assertIn("시연용 판독 켜짐", self.admin.get("/admin/companies").get_data(as_text=True))
        self.apply_event(c, files=[(io.BytesIO(visible), "가족관계.pdf")])
        app_id = self.last_app_id()
        with self.db() as conn:
            row = conn.execute("SELECT status, reject_reason FROM application WHERE id=?", (app_id,)).fetchone()
            self.assertEqual(row[0], "SUPPLEMENT")
            self.assertIn("자동 반송", row[1])
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM attachment WHERE application_id=?",
                                          (app_id,)).fetchone()[0], 0)
        # 뒷자리를 가린 PDF는 통과 (반송된 건은 처리 중이라 다른 직원으로)
        c2, _ = self.employee_client("D003")
        self.apply_event(c2, files=[(io.BytesIO(masked), "가족관계.pdf")])
        with self.db() as conn:
            self.assertEqual(conn.execute("SELECT status FROM application WHERE id=?",
                                          (self.last_app_id(),)).fetchone()[0], "SUBMITTED")

    def test_rule_answer_without_ai(self):
        c, _ = self.employee_client("D002")
        data = self.ask(c, "배우자 숙부 조사도 지원되나요?").get_json()
        self.assertEqual(data["source"], "rules")
        self.assertIn("아니요", data["answer"])
        data = self.ask(c, "아버지 돌아가시면 얼마 받아요?").get_json()
        self.assertEqual(data["source"], "rules")
        self.assertIn("네, 지원됩니다", data["answer"])
        self.assertIn("500,000원", data["answer"])
        # FAQ 버튼(똑같은 질문)은 FAQ 답을 그대로
        data = self.ask(c, "주민등록번호가 보이는 서류를 그대로 올려도 되나요?").get_json()
        self.assertEqual(data["source"], "faq")


class ForgotPasswordTest(Base):
    """비밀번호 찾기: 사번·이름이 맞으면 관리자에게 초기화 요청, 결과 문구는 항상 같음."""

    def test_request_reaches_admin_and_clears_after_reset(self):
        self.create_employee("P001", "김찾기")
        client = self.app.test_client()
        page = client.get("/login").get_data(as_text=True)
        self.assertIn('href="/password/forgot"', page)       # 로그인 화면의 '비밀번호 찾기' 링크
        self.assertNotIn('id="faq-bot"', page)                 # 로그인 화면에는 FAQ 없음
        client.get("/password/forgot")
        wrong = self.post(client, "/password/forgot", {"emp_no": "P001", "name": "다른이름"}).get_data(as_text=True)
        right = self.post(client, "/password/forgot", {"emp_no": "P001", "name": "김찾기"}).get_data(as_text=True)
        self.assertIn("요청을 보냈습니다", wrong)
        self.assertIn("요청을 보냈습니다", right)
        # 관리자 화면 오른쪽 아래 팝업 알림이 읽는 목록 (어느 회사 탭에 있어도 보임)
        home = self.admin.get("/admin/").get_data(as_text=True)
        self.assertIn('id="reset-toasts"', home)
        self.assertIn('id="faq-bot"', home)                    # 로그인 뒤에는 FAQ 보임
        feed = self.admin.get("/admin/reset-requests.json").get_json()["items"]
        self.assertEqual([i["emp_no"] for i in feed], ["P001"])
        self.assertEqual(feed[0]["name"], "김찾기")
        self.assertEqual(self.app.test_client().get("/admin/reset-requests.json").status_code in (302, 401, 403), True)
        users = self.admin.get("/admin/users").get_data(as_text=True)
        self.assertIn("비밀번호 초기화 요청 1건", users)
        self.assertIn("김찾기", users)
        with self.db() as conn:
            uid = conn.execute("SELECT id FROM user WHERE emp_no='P001'").fetchone()[0]
        self.post(self.admin, f"/admin/users/{uid}/reset-password")
        self.assertNotIn("비밀번호 초기화 요청", self.admin.get("/admin/users").get_data(as_text=True))
        self.assertEqual(self.admin.get("/admin/reset-requests.json").get_json()["items"], [])
