"""salary_refresh / salary_pay end to end: leavers, Paid rows, double-pay guard."""
from tests.base import DBTestCase, appmod, db  # noqa: F401 - base must import first


class PayrollRefreshTests(DBTestCase):
    def setUp(self):
        super().setUp()
        self.c = self.make_admin_client()

    def emp(self, status="Active", start=None, last=None):
        return db.execute("""INSERT INTO Employees (EmployeeName, Status, MonthlySalary, StartDate, LastWorkingDate)
                             VALUES ('E', ?, 3000, ?, ?)""", (status, start, last))

    def row(self, eid, y=2026, m=11):
        return db.query("SELECT * FROM SalaryPayments WHERE EmployeeID=? AND SalaryYear=? AND SalaryMonth=?",
                        (eid, y, m), one=True)

    def post(self, path, **data):
        return self.c.post(path, data=data)

    def generate_then_edit_last(self, status):
        eid = self.emp()
        self.post("/salary/generate", year=2026, month=11)
        self.assertEqual(self.row(eid)["BasicAmount"], 3000)
        db.execute("UPDATE Employees SET Status=?, LastWorkingDate='2026-11-10' WHERE EmployeeID=?", (status, eid))
        self.post("/salary/refresh", year=2026, month=11)
        return eid

    def test_pending_row_recalculated_after_last_working_date_active(self):
        self.assertEqual(self.row(self.generate_then_edit_last("Active"))["BasicAmount"], 1000)

    def test_pending_row_recalculated_after_last_working_date_inactive(self):
        r = self.row(self.generate_then_edit_last("Inactive"))
        self.assertEqual((r["BasicAmount"], r["Status"]), (1000, "Pending"))

    def test_inactive_leaver_in_month_gets_final_row_older_leaver_skipped(self):
        in_month = self.emp("Inactive", "2026-01-01", "2026-11-10")
        earlier = self.emp("Inactive", "2026-01-01", "2026-09-30")
        self.post("/salary/refresh", year=2026, month=11)
        self.assertEqual(self.row(in_month)["BasicAmount"], 1000)
        self.assertIsNone(self.row(earlier))

    def test_paid_row_untouched_and_reported(self):
        eid = self.emp()
        self.post("/salary/generate", year=2026, month=11)
        self.post(f"/salary/{self.row(eid)['PaymentID']}/pay")
        db.execute("UPDATE Employees SET LastWorkingDate='2026-11-10' WHERE EmployeeID=?", (eid,))
        resp = self.c.post("/salary/refresh", data={"year": 2026, "month": 11}, follow_redirects=True)
        self.assertEqual(self.row(eid)["BasicAmount"], 3000)
        self.assertIn(b"1 already Paid", resp.data)

    def test_duplicate_pay_does_not_deduct_advance_twice(self):
        eid = self.emp()
        db.execute("""INSERT INTO AdvancePayments (EmployeeID, AdvanceDate, Amount, RepaymentMonths,
                      MonthlyDeduction, BalanceRemaining, Status) VALUES (?, '2026-10-01', 1000, 10, 100, 1000, 'Active')""",
                   (eid,))
        self.post("/salary/generate", year=2026, month=11)
        pid = self.row(eid)["PaymentID"]
        self.post(f"/salary/{pid}/pay")
        resp = self.c.post(f"/salary/{pid}/pay", follow_redirects=True)
        bal = db.query("SELECT BalanceRemaining FROM AdvancePayments WHERE EmployeeID=?", (eid,), one=True)
        self.assertEqual(bal["BalanceRemaining"], 900)
        self.assertIn(b"already marked as paid", resp.data)
