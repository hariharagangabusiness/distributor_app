"""Regression tests for the Stock Issue reconcile guardrail: re-editing an
already-Reconciled issue must require a reason and be fully audited, and
editing a Sale entangled with one must be blocked. See the PR that
introduced these ("Guard reconciled Stock Issues against silent
double-counting") for the incident that prompted them.
"""
from tests.base import DBTestCase, appmod, db


class ReconcileGuardrailTests(DBTestCase):
    def test_fresh_reconciliation_succeeds_and_is_logged(self):
        emp = self.make_employee()
        prod = self.make_product()
        client = self.make_admin_client()
        issue_id = self.make_open_stock_issue(emp, prod, "2026-09-22", qty_issued=50)
        line = db.query("SELECT LineID FROM StockIssueLines WHERE IssueID=?", (issue_id,), one=True)

        resp = client.post(f"/stock-issues/{issue_id}/reconcile", data={
            f"qty_sold_{line['LineID']}": "30", f"qty_returned_{line['LineID']}": "20",
            f"qty_free_{line['LineID']}": "0", f"discount_amount_{line['LineID']}": "0",
            f"scheme_claim_{line['LineID']}": "0", f"comments_{line['LineID']}": "",
            "cash_amount": "3000", "bank_amount": "0", "notes": "",
        }, follow_redirects=True)

        self.assertEqual(resp.status_code, 200)
        issue = db.query("SELECT Status FROM StockIssues WHERE IssueID=?", (issue_id,), one=True)
        self.assertEqual(issue["Status"], "Reconciled")
        actions = [r["Action"] for r in db.query(
            "SELECT Action FROM StockIssueAuditLog WHERE IssueID=?", (issue_id,))]
        self.assertIn("Reconciled", actions)

    def test_reedit_without_reason_is_blocked_and_changes_nothing(self):
        emp = self.make_employee()
        prod = self.make_product()
        client = self.make_admin_client()
        issue_id = self.make_reconciled_stock_issue(emp, prod, "2026-09-21", qty_issued=140, qty_sold=40)
        line = db.query("SELECT LineID, QtySold FROM StockIssueLines WHERE IssueID=?", (issue_id,), one=True)

        resp = client.post(f"/stock-issues/{issue_id}/reconcile", data={
            f"qty_sold_{line['LineID']}": "140", f"qty_returned_{line['LineID']}": "0",
            f"qty_free_{line['LineID']}": "0", f"discount_amount_{line['LineID']}": "0",
            f"scheme_claim_{line['LineID']}": "0", f"comments_{line['LineID']}": "",
            "cash_amount": "800", "bank_amount": "0", "notes": "",
            # no reopen_reason
        }, follow_redirects=True)

        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"reason is required", resp.data)
        after = db.query("SELECT QtySold FROM StockIssueLines WHERE LineID=?", (line["LineID"],), one=True)
        self.assertEqual(after["QtySold"], line["QtySold"], "nothing should change without a reason")

    def test_reedit_with_reason_applies_and_logs_the_diff(self):
        emp = self.make_employee()
        prod = self.make_product()
        client = self.make_admin_client()
        issue_id = self.make_reconciled_stock_issue(emp, prod, "2026-09-21", qty_issued=140, qty_sold=40)
        line = db.query("SELECT LineID FROM StockIssueLines WHERE IssueID=?", (issue_id,), one=True)

        resp = client.post(f"/stock-issues/{issue_id}/reconcile", data={
            f"qty_sold_{line['LineID']}": "45", f"qty_returned_{line['LineID']}": "0",
            f"qty_free_{line['LineID']}": "0", f"discount_amount_{line['LineID']}": "0",
            f"scheme_claim_{line['LineID']}": "0", f"comments_{line['LineID']}": "",
            "cash_amount": "900", "bank_amount": "0", "notes": "",
            "reopen_reason": "Original count missed 5 units sold late in the day.",
        }, follow_redirects=True)

        self.assertEqual(resp.status_code, 200)
        after = db.query("SELECT QtySold FROM StockIssueLines WHERE LineID=?", (line["LineID"],), one=True)
        self.assertEqual(after["QtySold"], 45)
        actions = [r["Action"] for r in db.query(
            "SELECT Action FROM StockIssueAuditLog WHERE IssueID=? ORDER BY LogID", (issue_id,))]
        self.assertEqual(actions, ["Reopened & Re-Reconciled", "Line Corrected", "Re-Reconciled"])

    def test_admin_editing_entangled_sale_is_allowed_and_logged(self):
        emp = self.make_employee()
        cust = self.make_customer()
        prod = self.make_product()
        client = self.make_admin_client()
        issue_id = self.make_reconciled_stock_issue(emp, prod, "2026-09-21", qty_issued=140, qty_sold=40)

        with appmod.app.app_context():
            sale_id = appmod.create_sale(
                customer_id=cust, sale_date="2026-09-21", status="Completed", payment_status="Unpaid",
                payment_due_date=None, amount_received=0, notes=None, place_of_supply_code="36",
                lines=[(prod, 100, 100.0)], employee_id=emp)

        resp = client.post(f"/sales/{sale_id}/edit", data={
            "product_id[]": [str(prod)], "qty[]": ["100"], "unit_price[]": ["100"],
            "discount_amount[]": ["0"], "sale_date": "2026-09-21", "status": "Completed",
            "payment_status": "Paid", "cash_amount": "500", "bank_amount": "0",
            "customer_id": str(cust), "employee_id": str(emp), "place_of_supply_code": "36",
            "edit_reason": "payment collected late",
        }, follow_redirects=True)

        self.assertEqual(resp.status_code, 200)
        after = db.query("SELECT AmountReceived FROM Sales WHERE SaleID=?", (sale_id,), one=True)
        self.assertEqual(after["AmountReceived"], 500, "Admin may edit a reconciled sale with a reason")
        logged = [r["Action"] for r in db.query(
            "SELECT Action FROM StockIssueAuditLog WHERE IssueID=?", (issue_id,))]
        self.assertIn("Reconciled Sale Edited (Admin)", logged)

    def test_editing_unrelated_sale_still_works(self):
        """Sanity check: the entanglement guard must not block ordinary
        edits to sales that have nothing to do with a reconciled issue."""
        cust = self.make_customer()
        prod = self.make_product()
        client = self.make_admin_client()

        with appmod.app.app_context():
            sale_id = appmod.create_sale(
                customer_id=cust, sale_date="2026-09-21", status="Completed", payment_status="Unpaid",
                payment_due_date=None, amount_received=0, notes=None, place_of_supply_code="36",
                lines=[(prod, 5, 100.0)])  # no employee_id -> never entangled

        resp = client.post(f"/sales/{sale_id}/edit", data={
            "product_id[]": [str(prod)], "qty[]": ["5"], "unit_price[]": ["100"],
            "discount_amount[]": ["0"], "sale_date": "2026-09-21", "status": "Completed",
            "payment_status": "Paid", "cash_amount": "500", "bank_amount": "0",
            "customer_id": str(cust), "employee_id": "", "place_of_supply_code": "36",
            "edit_reason": "test",
        }, follow_redirects=True)

        self.assertEqual(resp.status_code, 200)
        after = db.query("SELECT AmountReceived, PaymentStatus FROM Sales WHERE SaleID=?", (sale_id,), one=True)
        self.assertEqual(after["AmountReceived"], 500)
        self.assertEqual(after["PaymentStatus"], "Paid")


class SaleIssueLockingTests(DBTestCase):
    """A Sale credited against (or dated within) a Reconciled Stock Issue is part of that closed book:
    it can't be rewritten, cancelled or deleted directly, only have its Notes/Due Date changed."""

    def _entangled_sale(self):
        emp, cust, prod = self.make_employee(), self.make_customer(), self.make_product()
        issue_id = self.make_open_stock_issue(emp, prod, "2026-09-21", qty_issued=100)
        with appmod.app.app_context():
            sale_id = appmod.create_sale(
                customer_id=cust, sale_date="2026-09-21", status="Completed", payment_status="Unpaid",
                payment_due_date=None, amount_received=0, notes=None, place_of_supply_code="36",
                lines=[(prod, 10, 100.0)], employee_id=emp)
        line = db.query("SELECT LineID FROM StockIssueLines WHERE IssueID=?", (issue_id,), one=True)
        client = self.make_admin_client()
        client.post(f"/stock-issues/{issue_id}/reconcile", data={
            f"qty_sold_{line['LineID']}": "10", f"qty_returned_{line['LineID']}": "90",
            f"qty_free_{line['LineID']}": "0", f"discount_amount_{line['LineID']}": "0",
            f"scheme_claim_{line['LineID']}": "0", f"comments_{line['LineID']}": "",
            "cash_amount": "0", "bank_amount": "0", "notes": ""})
        self.assertEqual(db.query("SELECT Status FROM StockIssues WHERE IssueID=?", (issue_id,), one=True)["Status"],
                         "Reconciled")
        self.ctx = dict(emp=emp, cust=cust, prod=prod, issue_id=issue_id, sale_id=sale_id, line_id=line["LineID"])
        return client

    def _edit_data(self, **over):
        c = self.ctx
        data = {"customer_id": c["cust"], "sale_date": "2026-09-21", "status": "Completed", "payment_status": "Unpaid",
                "product_id[]": [c["prod"]], "qty[]": ["10"], "unit_price[]": ["100"], "discount_amount[]": ["0"],
                "employee_id": c["emp"], "cash_amount": "0", "bank_amount": "0", "notes": "", "payment_due_date": "",
                "place_of_supply_code": "36"}
        data.update(over)
        return data

    def _qty_sold(self):
        return db.query("SELECT QtySold FROM StockIssueLines WHERE LineID=?", (self.ctx["line_id"],), one=True)["QtySold"]

    def test_cancelling_a_completed_entangled_sale_raises_and_leaves_qty_sold(self):
        self._entangled_sale()
        c = self.ctx
        invoice = db.query("SELECT InvoiceNumber FROM Sales WHERE SaleID=?", (c["sale_id"],), one=True)["InvoiceNumber"]
        with appmod.app.app_context():
            with self.assertRaises(appmod.SaleStockIssueLockedError) as raised:
                appmod.create_sale(
                    customer_id=c["cust"], sale_date="2026-09-21", status="Cancelled", payment_status="Unpaid",
                    payment_due_date=None, amount_received=0, notes=None, place_of_supply_code="36",
                    lines=[(c["prod"], 10, 100.0)], employee_id=c["emp"], sale_id=c["sale_id"], invoice_no=invoice)
        self.assertEqual(raised.exception.issue_id, c["issue_id"])
        self.assertEqual(self._qty_sold(), 10)

    def _issue_figures(self):
        return db.query("SELECT ExpectedAmount FROM StockIssues WHERE IssueID=?", (self.ctx["issue_id"],), one=True)["ExpectedAmount"]

    def _edit_logs(self):
        return db.query("SELECT * FROM SaleEditLog WHERE SaleID=? ORDER BY LogID", (self.ctx["sale_id"],))

    def test_edit_without_reason_is_rejected_and_changes_nothing(self):
        client = self._entangled_sale()
        for reason in (None, "", "   "):
            data = self._edit_data(notes="x")
            if reason is not None:
                data["edit_reason"] = reason
            resp = client.post(f"/sales/{self.ctx['sale_id']}/edit", data=data, follow_redirects=True)
            self.assertIn(b"Edit Reason is required", resp.data)
        self.assertEqual(db.query("SELECT Notes FROM Sales WHERE SaleID=?", (self.ctx["sale_id"],), one=True)["Notes"] or "", "")
        self.assertEqual(len(self._edit_logs()), 0)

    def test_non_admin_cannot_edit_a_reconciled_sale(self):
        self._entangled_sale()
        staff = self.make_role_client("Staff")
        staff.post(f"/sales/{self.ctx['sale_id']}/edit", data=self._edit_data(qty=["12"], edit_reason="r"),
                   follow_redirects=True)
        self.assertEqual(self._qty_sold(), 10)
        self.assertEqual(len(self._edit_logs()), 0)
        # and the engine itself still refuses without the Admin override
        with appmod.app.app_context():
            with self.assertRaises(appmod.SaleStockIssueLockedError):
                appmod.create_sale(customer_id=self.ctx["cust"], sale_date="2026-09-21", status="Completed",
                                   payment_status="Unpaid", payment_due_date=None, amount_received=0, notes=None,
                                   place_of_supply_code="36", lines=[(self.ctx["prod"], 12, 100.0)],
                                   employee_id=self.ctx["emp"], sale_id=self.ctx["sale_id"])

    def test_admin_non_inventory_edit_keeps_issue_figures_and_logs_diff(self):
        client = self._entangled_sale()
        sid, before_expected = self.ctx["sale_id"], self._issue_figures()
        resp = client.post(f"/sales/{sid}/edit", data=self._edit_data(
            notes="delivered to gate 2", payment_due_date="2026-10-15", edit_reason="fix notes"), follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        sale = db.query("SELECT Notes, PaymentDueDate FROM Sales WHERE SaleID=?", (sid,), one=True)
        self.assertEqual((sale["Notes"], sale["PaymentDueDate"]), ("delivered to gate 2", "2026-10-15"))
        self.assertEqual(self._qty_sold(), 10)
        self.assertEqual(self._issue_figures(), before_expected)
        log, = self._edit_logs()
        self.assertEqual((log["EditReason"], log["IsReconciledOverride"], log["StockIssueID"], log["EditedByUsername"]),
                         ("fix notes", 1, self.ctx["issue_id"], "test_admin"))
        import json
        ch = json.loads(log["ChangesJSON"])
        self.assertEqual(ch["header"]["Notes"], [None, "delivered to gate 2"])
        self.assertEqual(ch["lines"], {})
        self.assertIn(b"fix notes", client.get(f"/sales/{sid}").data)

    def test_admin_quantity_edit_applies_delta_to_stock_issue_and_audit(self):
        client = self._entangled_sale()
        sid, issue_id = self.ctx["sale_id"], self.ctx["issue_id"]
        db.execute("UPDATE StockIssueLines SET QtyReturned=80 WHERE LineID=?", (self.ctx["line_id"],))  # room for +2
        resp = client.post(f"/sales/{sid}/edit", data=self._edit_data(**{"qty[]": ["12"], "edit_reason": "2 more units"}),
                           follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(db.query("SELECT SUM(Qty) q FROM SalesLines WHERE SaleID=?", (sid,), one=True)["q"], 12)
        self.assertEqual(self._qty_sold(), 12)
        self.assertEqual(self._issue_figures(), 1200)
        log, = self._edit_logs()
        import json
        line = json.loads(log["ChangesJSON"])["lines"]["Test Product"]
        self.assertEqual((line[0]["qty"], line[1]["qty"]), (10, 12))
        audit = db.query("SELECT NewValue FROM StockIssueAuditLog WHERE IssueID=? AND Action='Reconciled Sale Edited (Admin)'",
                         (issue_id,), one=True)
        self.assertIn("2 more units", audit["NewValue"])
        # reducing again nets back out
        client.post(f"/sales/{sid}/edit", data=self._edit_data(**{"qty[]": ["4"], "edit_reason": "returned 8"}))
        self.assertEqual(self._qty_sold(), 4)
        self.assertEqual(self._issue_figures(), 400)

    def test_cancelling_via_the_edit_route_by_admin_uncredits_the_issue(self):
        client = self._entangled_sale()
        client.post(f"/sales/{self.ctx['sale_id']}/edit",
                    data=self._edit_data(status="Cancelled", edit_reason="customer cancelled"))
        self.assertEqual(self._qty_sold(), 0)
        self.assertEqual(self._issue_figures(), 0)

    def test_deleting_a_credited_entangled_sale_unlinks_and_corrects_the_issue(self):
        """Unlike editing/cancelling, deleting a sale that's actually CREDITED against a
        Reconciled issue's line must be let through - it's the only way to ever remove such
        a sale - and must un-credit that line and recalculate the issue's own figures."""
        client = self._entangled_sale()
        sid = self.ctx["sale_id"]
        issue_id = self.ctx["issue_id"]
        resp = client.post(f"/sales/{sid}/delete", data={"delete_reason": "wrong customer, re-entering"},
                           follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(db.query("SELECT COUNT(*) c FROM Sales WHERE SaleID=?", (sid,), one=True)["c"], 0)
        self.assertEqual(self._qty_sold(), 0)
        self.assertEqual(db.query("SELECT COUNT(*) c FROM SaleStockIssueLinks WHERE SaleID=?", (sid,), one=True)["c"], 0)
        issue = db.query("""SELECT ExpectedAmount, Discrepancy, AmountDue, PaymentStatus
                          FROM StockIssues WHERE IssueID=?""", (issue_id,), one=True)
        self.assertEqual((issue["ExpectedAmount"], issue["Discrepancy"], issue["AmountDue"], issue["PaymentStatus"]),
                         (0, 0, 0, "Paid"))
        actions = [r["Action"] for r in db.query("SELECT Action FROM StockIssueAuditLog WHERE IssueID=?",
                                                  (issue_id,))]
        self.assertIn("Sale Unlinked & Deleted", actions)

    def test_deleting_a_sale_merely_dated_within_a_reconciled_issue_stays_blocked(self):
        """No actual SaleStockIssueLinks credit here (the issue didn't exist yet when this sale
        was made) - nothing to un-credit or safely recalculate, so this stays fully blocked."""
        emp, cust, prod = self.make_employee(), self.make_customer(), self.make_product()
        with appmod.app.app_context():
            sale_id = appmod.create_sale(
                customer_id=cust, sale_date="2026-09-21", status="Completed", payment_status="Paid",
                payment_due_date=None, amount_received=1000, notes=None, place_of_supply_code="36",
                lines=[(prod, 10, 100.0)], employee_id=emp)
        self.make_reconciled_stock_issue(emp, prod, "2026-09-21", qty_issued=50, qty_sold=5)
        client = self.make_admin_client()
        resp = client.post(f"/sales/{sale_id}/delete", data={"delete_reason": "oops"}, follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Reopen &amp; Correct", resp.data)
        self.assertEqual(db.query("SELECT COUNT(*) c FROM Sales WHERE SaleID=?", (sale_id,), one=True)["c"], 1)

    def test_deleting_a_stock_issue_with_credited_sales_is_rejected_without_partial_deletes(self):
        emp, cust, prod = self.make_employee(), self.make_customer(), self.make_product()
        issue_id = self.make_open_stock_issue(emp, prod, "2026-09-21", qty_issued=100)
        db.execute("""INSERT INTO InventoryTransactions (ProductID, TransactionDate, TransactionType, QtyChange, RefType, RefID)
                    VALUES (?,?,?,?,?,?)""", (prod, "2026-09-21", "Issue", -100, "StockIssue", issue_id))
        with appmod.app.app_context():
            appmod.create_sale(customer_id=cust, sale_date="2026-09-21", status="Completed", payment_status="Unpaid",
                               payment_due_date=None, amount_received=0, notes=None, place_of_supply_code="36",
                               lines=[(prod, 10, 100.0)], employee_id=emp)
        resp = self.make_admin_client().post(f"/stock-issues/{issue_id}/delete", follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"credited against it", resp.data)
        self.assertEqual(db.query("SELECT COUNT(*) c FROM StockIssues WHERE IssueID=?", (issue_id,), one=True)["c"], 1)
        self.assertEqual(db.query("""SELECT COUNT(*) c FROM InventoryTransactions
                                   WHERE RefType='StockIssue' AND RefID=?""", (issue_id,), one=True)["c"], 1)

    def test_lock_message_matches_the_reopen_and_correct_workflow(self):
        from core.helpers import locked_sale_message
        msg = locked_sale_message(7, "edit")
        self.assertIn("Reopen & Correct", msg)
        self.assertIn("Stock Issue #7", msg)
        self.assertNotIn("then retry", msg)  # reopening never unlocks the sale itself
        self.assertIn("Notes and Due Date", msg)
        self.assertNotIn("Notes and Due Date", locked_sale_message(7, "delete"))
