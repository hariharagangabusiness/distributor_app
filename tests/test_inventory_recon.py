"""Inventory Recon: ledger-derived expected stock (qty + Rs), as-of accuracy, audit-only monthly
sign-off (locking, no ledger change, carry-forward), Inception-to-Date, access control and CSRF."""
from tests.base import DBTestCase, appmod  # must be first: points DB_PATH at a throwaway file

import sqlite3

import db
from core import recon


def led(pid, date, ttype, qty):
    db.execute("""INSERT INTO InventoryTransactions (ProductID, TransactionDate, TransactionType, QtyChange, RefType)
                  VALUES (?,?,?,?,'Manual')""", (pid, date, ttype, qty))


def ledger_total():
    return db.query("SELECT COALESCE(SUM(QtyChange),0) t, COUNT(*) n FROM InventoryTransactions", one=True)


class ReconBase(DBTestCase):
    def setUp(self):
        super().setUp()
        self.pid = self.make_product("Widget", cost_price=50.0)
        cust, emp = self.make_customer(), self.make_employee()
        led(self.pid, "2026-09-01", "Opening Stock", 100)
        led(self.pid, "2026-09-05", "Purchase", 50)
        sale = lambda **kw: appmod.create_sale(customer_id=cust, payment_status="Paid", payment_due_date=None,
                                               amount_received=0, notes=None, place_of_supply_code="36", **kw)
        sale(sale_date="2026-09-10", status="Completed", lines=[(self.pid, 20, 100.0)])           # direct sale -20
        sale(sale_date="2026-09-11", status="Draft", lines=[(self.pid, 7, 100.0)])                # draft: no stock effect
        # Stock issue of 10 (ledger Issue -10), then a sale of 4 by that salesperson is credited to the
        # issue - it must NOT add a second deduction.
        self.make_open_stock_issue(emp, self.pid, "2026-09-12", 10)
        led(self.pid, "2026-09-12", "Issue", -10)
        sale(sale_date="2026-09-12", status="Completed", lines=[(self.pid, 4, 100.0)], employee_id=emp)
        sid = sale(sale_date="2026-09-13", status="Completed", lines=[(self.pid, 5, 100.0)])      # later cancelled
        inv = db.query("SELECT InvoiceNumber FROM Sales WHERE SaleID=?", (sid,), one=True)["InvoiceNumber"]
        sale(sale_date="2026-09-13", status="Cancelled", lines=[(self.pid, 5, 100.0)], sale_id=sid, invoice_no=inv)
        led(self.pid, "2026-09-14", "Return-In", 2)
        led(self.pid, "2026-09-20", "Adjustment-Out", -3)
        led(self.pid, "2026-10-02", "Purchase", 30)

    def row(self, rows):
        return next(r for r in rows if r["ProductID"] == self.pid)


class ExpectedStockTests(ReconBase):
    def test_quantities_and_values_cycle_one(self):
        r = self.row(recon.compute("2026-09-01", "2026-09-30"))
        self.assertEqual((r["opening_qty"], r["purchased_qty"], r["sold_qty"], r["adjusted_qty"], r["expected_qty"]),
                         (100, 50, 28, -3, 119))  # sold = 20 direct + 10 issued - 2 returned (net); draft/cancelled/credited-sale add nothing
        self.assertEqual((r["opening_val"], r["purchased_val"], r["sold_val"], r["adjusted_val"], r["expected_val"]),
                         (5000, 2500, 1400, -150, 5950))
        self.assertIsNone(r["variance_qty"])

    def test_variance_and_value(self):
        r = self.row(recon.compute("2026-09-01", "2026-09-30", physical={self.pid: 115}))
        self.assertEqual((r["variance_qty"], r["variance_val"], r["physical_val"]), (-4, -200, 5750))

    def test_as_of_point_in_time(self):
        r = self.row(recon.compute("2026-09-01", "2026-09-10"))
        self.assertEqual((r["purchased_qty"], r["sold_qty"], r["adjusted_qty"], r["expected_qty"]), (50, 20, 0, 130))
        r = self.row(recon.compute("2026-09-01", "2026-09-04"))
        self.assertEqual((r["purchased_qty"], r["expected_qty"]), (0, 100))


class SignOffTests(ReconBase):
    def sign(self, physical=115, end="2026-09-30"):
        c = recon.get_open_cycle()
        self.assertEqual(c["period_start"], "2026-09-01")  # business inception = earliest ledger date
        recon.save_counts(c["id"], {self.pid: physical}, {self.pid: "recount done"})
        recon.sign_off(c["id"], end, user_id=None, notes="Sept audit")
        return c["id"]

    def test_signoff_snapshots_locks_and_does_not_touch_ledger(self):
        before = ledger_total()
        cid = self.sign()
        self.assertEqual(tuple(ledger_total()), tuple(before))  # audit-only
        cyc = db.query("SELECT * FROM inventory_recon_cycles WHERE id=?", (cid,), one=True)
        self.assertEqual((cyc["status"], cyc["period_end"], cyc["notes"]), ("signed_off", "2026-09-30", "Sept audit"))
        ln = db.query("SELECT * FROM inventory_recon_lines WHERE cycle_id=?", (cid,), one=True)
        self.assertEqual((ln["expected_qty"], ln["expected_val"], ln["physical_qty"], ln["variance_qty"],
                          ln["variance_val"], ln["remarks"]), (119, 5950, 115, -4, -200, "recount done"))
        # next cycle opened the day after, opening carried from the counted physical qty
        nxt = recon.get_open_cycle()
        self.assertEqual((nxt["status"], nxt["period_start"]), ("open", "2026-10-01"))
        r = self.row(recon.open_cycle_rows(nxt, "2026-10-31"))
        self.assertEqual((r["opening_qty"], r["purchased_qty"], r["expected_qty"]), (115, 30, 145))

    def test_uncounted_product_carries_expected_qty(self):
        cid = recon.get_open_cycle()["id"]
        recon.sign_off(cid, "2026-09-30", None)
        r = self.row(recon.open_cycle_rows(recon.get_open_cycle(), "2026-10-31"))
        self.assertEqual(r["opening_qty"], 119)

    def test_signed_off_cycle_is_immutable(self):
        cid = self.sign()
        with self.assertRaises(ValueError):
            recon.save_counts(cid, {self.pid: 1}, {})
        with self.assertRaises(ValueError):
            recon.sign_off(cid, "2026-09-30", None)
        for sql in ("UPDATE inventory_recon_lines SET physical_qty=0 WHERE cycle_id=?",
                    "DELETE FROM inventory_recon_lines WHERE cycle_id=?",
                    "UPDATE inventory_recon_cycles SET notes='x' WHERE id=?",
                    "DELETE FROM inventory_recon_cycles WHERE id=?"):
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(sql, (cid,))

    def test_invalid_period_end_rejected(self):
        cid = recon.get_open_cycle()["id"]
        for bad in ("", "nope", "2026-08-31", "2999-01-01"):  # blank, garbage, before start, future
            with self.assertRaises(ValueError):
                recon.sign_off(cid, bad, None)
        self.assertEqual(db.query("SELECT status FROM inventory_recon_cycles WHERE id=?", (cid,), one=True)["status"], "open")

    def test_itd_across_signed_off_cycles(self):
        self.sign()
        r = self.row(recon.itd_rows("2026-10-31"))
        self.assertEqual((r["opening_qty"], r["purchased_qty"], r["sold_qty"], r["adjusted_qty"], r["expected_qty"]),
                         (100, 80, 28, -3, 149))
        # counted 115 + 30 purchased since = 145 vs ledger-expected 149 -> the unresolved -4 persists
        self.assertEqual((r["physical_qty"], r["variance_qty"], r["variance_val"]), (145, -4, -200))


class ReconRouteTests(ReconBase):
    def grant(self, role, *keys):
        for k in keys:
            db.execute("INSERT INTO RoleTabPermissions (Role, TabKey, Allowed) VALUES (?,?,1)", (role, k))

    def test_pages_and_exports_render_for_admin(self):
        c = self.make_admin_client()
        for url in ("/inventory-recon", "/inventory-recon?view=itd&as_of=2026-09-30",
                    f"/inventory-recon/{self.pid}/drill?start=2026-09-01&end=2026-09-30"):
            self.assertEqual(c.get(url).status_code, 200, url)
        csv = c.get("/inventory-recon/export?fmt=csv&as_of=2026-09-30")
        self.assertIn(b"Widget", csv.data)
        self.assertEqual(c.get("/inventory-recon/export?fmt=pdf").status_code, 200)

    def test_view_permission_enforced(self):
        c = self.make_role_client("Staff")
        r = c.get("/inventory-recon")
        self.assertEqual(r.status_code, 302)
        self.assertNotIn("/inventory-recon", r.headers["Location"])
        self.grant("Staff", "inventory_recon")
        self.assertEqual(c.get("/inventory-recon").status_code, 200)

    def test_signoff_permission_separate_from_view(self):
        c = self.make_role_client("Manager")
        self.grant("Manager", "inventory_recon")
        cid = recon.get_open_cycle()["id"]
        r = c.post("/inventory-recon/signoff", data={"cycle_id": cid, "period_end": "2026-09-30"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(db.query("SELECT status FROM inventory_recon_cycles WHERE id=?", (cid,), one=True)["status"], "open")
        self.grant("Manager", "inventory_recon_signoff")
        c.post("/inventory-recon/signoff", data={"cycle_id": cid, "period_end": "2026-09-30", "notes": "ok"})
        self.assertEqual(db.query("SELECT status FROM inventory_recon_cycles WHERE id=?", (cid,), one=True)["status"], "signed_off")

    def test_signoff_without_view_permission_denied(self):
        c = self.make_role_client("Supervisor")
        self.grant("Supervisor", "inventory_recon_signoff")  # sign-off alone is not enough
        cid = recon.get_open_cycle()["id"]
        c.post("/inventory-recon/signoff", data={"cycle_id": cid, "period_end": "2026-09-30"})
        self.assertEqual(db.query("SELECT status FROM inventory_recon_cycles WHERE id=?", (cid,), one=True)["status"], "open")

    def test_access_control_page_lists_recon_tabs(self):
        html = self.make_admin_client().get("/settings/access-control").get_data(as_text=True)
        self.assertIn("inventory_recon_signoff", html)

    def test_signoff_requires_csrf_token(self):
        c = self.make_admin_client()
        cid = recon.get_open_cycle()["id"]
        appmod.app.config["WTF_CSRF_ENABLED"] = True
        try:
            r = c.post("/inventory-recon/signoff", data={"cycle_id": cid, "period_end": "2026-09-30"})
        finally:
            appmod.app.config["WTF_CSRF_ENABLED"] = False
        self.assertEqual(r.status_code, 400)
        self.assertEqual(db.query("SELECT status FROM inventory_recon_cycles WHERE id=?", (cid,), one=True)["status"], "open")

    def test_admin_signoff_and_prefill_via_route(self):
        c = self.make_admin_client()
        cid = recon.get_open_cycle()["id"]
        c.post("/inventory-recon/save", data={"cycle_id": cid, "action": "prefill", f"phys_{self.pid}": ""})
        live = db.query("SELECT SUM(QtyChange) s FROM InventoryTransactions WHERE ProductID=?", (self.pid,), one=True)["s"]
        self.assertEqual(db.query("SELECT physical_qty FROM inventory_recon_lines WHERE cycle_id=?", (cid,), one=True)["physical_qty"], live)
        before = tuple(ledger_total())
        c.post("/inventory-recon/signoff", data={"cycle_id": cid, "period_end": "2026-09-30", f"phys_{self.pid}": "115"})
        self.assertEqual(tuple(ledger_total()), before)
        self.assertEqual(db.query("SELECT physical_qty FROM inventory_recon_lines WHERE cycle_id=?", (cid,), one=True)["physical_qty"], 115)


if __name__ == "__main__":
    import unittest
    unittest.main()
