"""Employee Start Date / Last Working Date cap on salary calculation."""
from tests.base import DBTestCase, appmod, db  # noqa: F401 - base must import first

from blueprints.payroll import compute_salary_figures


class EmploymentDateTests(DBTestCase):
    def emp(self, start=None, last=None):
        eid = db.execute("""INSERT INTO Employees (EmployeeName, Status, MonthlySalary, StartDate, LastWorkingDate)
                            VALUES ('E', 'Active', 3000, ?, ?)""", (start, last))
        return db.query("SELECT * FROM Employees WHERE EmployeeID=?", (eid,), one=True)

    def basic(self, e, y=2026, m=11):  # November 2026 has 30 days -> 100/day
        return compute_salary_figures(e, y, m)["basic"]

    def test_full_month_when_active_all_month(self):
        self.assertEqual(self.basic(self.emp("2026-01-01", "2026-12-31")), 3000)
        self.assertEqual(self.basic(self.emp()), 3000)

    def test_mid_month_start_is_pro_rated_and_start_day_counts(self):
        self.assertEqual(self.basic(self.emp(start="2026-11-11")), 2000)  # 11th..30th = 20 days

    def test_mid_month_last_working_date_never_pays_later_days(self):
        self.assertEqual(self.basic(self.emp(last="2026-11-10")), 1000)  # 1st..10th = 10 days

    def test_start_and_last_in_same_month(self):
        self.assertEqual(self.basic(self.emp("2026-11-06", "2026-11-15")), 1000)

    def test_zero_before_start_and_after_last_working_date(self):
        e = self.emp("2026-11-11", "2026-11-20")
        self.assertEqual(self.basic(e, m=10), 0)
        self.assertEqual(self.basic(e, m=12), 0)
        self.assertEqual(compute_salary_figures(e, 2026, 12)["net"], 0)

    def test_legacy_join_date_still_caps_when_no_start_date(self):
        eid = db.execute("INSERT INTO Employees (EmployeeName, Status, MonthlySalary, JoinDate) "
                         "VALUES ('J','Active',3000,'2026-11-21')")
        e = db.query("SELECT * FROM Employees WHERE EmployeeID=?", (eid,), one=True)
        self.assertEqual(self.basic(e), 1000)

    def form(self, **over):
        data = {"employee_name": "Form Emp", "designation": "", "phone": "", "join_date": "",
                "monthly_salary": "3000", "bank_account": "", "status": "Active",
                "start_date": "2026-11-10", "last_working_date": "2026-11-20"}
        data.update(over)
        return self.make_admin_client().post("/employees/new", data=data)

    def test_form_saves_both_dates(self):
        self.assertEqual(self.form().status_code, 302)
        r = db.query("SELECT * FROM Employees WHERE EmployeeName='Form Emp'", one=True)
        self.assertEqual((r["StartDate"], r["LastWorkingDate"]), ("2026-11-10", "2026-11-20"))

    def test_form_rejects_last_working_date_before_start(self):
        resp = self.form(last_working_date="2026-11-09")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"before Start Date", resp.data)
        self.assertIsNone(db.query("SELECT 1 FROM Employees WHERE EmployeeName='Form Emp'", one=True))

    def test_blank_dates_are_stored_as_null(self):
        self.form(start_date="", last_working_date="")
        r = db.query("SELECT * FROM Employees WHERE EmployeeName='Form Emp'", one=True)
        self.assertIsNone(r["StartDate"])
        self.assertIsNone(r["LastWorkingDate"])

    def test_list_and_attendance_pages_render(self):
        self.emp("2026-11-10", "2026-11-20")
        c = self.make_admin_client()
        self.assertIn(b"10-11-2026", c.get("/employees").data.replace(b"/", b"-"))
        self.assertEqual(c.get("/attendance?year=2026&month=11").status_code, 200)
