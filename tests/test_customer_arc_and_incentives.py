"""Customer-level ARC pricing and volume incentives: Admin-only setup, price lock, slab maths, payouts."""
from tests.base import DBTestCase, appmod, db  # noqa: F401 - base must import first

import migrate_customer_arc_and_incentives
from core import customer_dupes, customer_pricing as pricing
from datetime import date

DAY = "2026-05-10"


class Base(DBTestCase):
    def setUp(self):
        super().setUp()
        self.cust = self.make_customer("Head Office")
        self.prod = self.make_product(selling_price=100.0)
        db.execute("INSERT OR REPLACE INTO RoleTabPermissions (Role, TabKey, Allowed) VALUES ('Manager','customers',1)")
        db.execute("INSERT OR REPLACE INTO RoleTabPermissions (Role, TabKey, Allowed) VALUES ('Manager','sales',1)")
        self.admin = self.make_admin_client()
        self.staff = self.make_role_client("Manager")

    def activate_arc(self, rate=80, min_qty=0, valid_from="2026-04-01", valid_to="2026-06-30", on=True):
        if on:
            db.execute("UPDATE Customers SET ArcActive=1 WHERE CustomerID=?", (self.cust,))
        return db.execute("""INSERT INTO CustomerArcRates (CustomerID, ProductID, ContractRate, MinQty, ValidFrom, ValidTo)
                           VALUES (?,?,?,?,?,?)""", (self.cust, self.prod, rate, min_qty, valid_from, valid_to))

    def sale_data(self, price, qtys=(5,), sale_date=DAY):
        return {"customer_id": str(self.cust), "customer_name": "Head Office", "sale_date": sale_date,
                "status": "Completed", "payment_status": "Unpaid", "place_of_supply_code": "36",
                "product_id[]": [str(self.prod)] * len(qtys), "qty[]": [str(q) for q in qtys],
                "unit_price[]": [str(price)] * len(qtys), "discount_amount[]": ["0"] * len(qtys),
                "edit_reason": "test"}

    def prices(self):
        return [r["UnitPrice"] for r in db.query(
            "SELECT UnitPrice FROM SalesLines WHERE SaleID=(SELECT MAX(SaleID) FROM Sales)")]

    def sale(self, taxable, qty, sale_date=DAY, status="Completed", cust=None):
        sid = db.execute("INSERT INTO Sales (InvoiceNumber, CustomerID, SaleDate, Status, TaxableAmount) VALUES (?,?,?,?,?)",
                         (f"T-{db.query('SELECT COUNT(*) c FROM Sales', one=True)['c']}", cust or self.cust,
                          sale_date, status, taxable))
        db.execute("INSERT INTO SalesLines (SaleID, ProductID, Qty, UnitPrice, LineTotal) VALUES (?,?,?,?,?)",
                   (sid, self.prod, qty, taxable / qty, taxable))

    def slab(self, low, high, kind, value):
        db.execute("""INSERT INTO CustomerIncentiveSlabs (CustomerID, MinThreshold, MaxThreshold, RewardType, RewardValue)
                    VALUES (?,?,?,?,?)""", (self.cust, low, high, kind, value))

    def customer(self):
        return db.query("SELECT * FROM Customers WHERE CustomerID=?", (self.cust,), one=True)

    def progress(self, ids=None):
        return pricing.incentive_progress(self.customer(), ids or [self.cust], date(2026, 5, 20))


class AdminOnlyTests(Base):
    def posts(self):
        base = f"/customers/{self.cust}"
        return [(base + "/arc", {"arc_active": "on"}),
                (base + "/arc/rates", {"product_id": self.prod, "contract_rate": "80", "min_qty": "0", "status": "Active"}),
                (base + "/incentive", {"incentive_active": "on", "period_type": "Monthly", "metric_type": "Turnover"}),
                (base + "/incentive/slabs", {"min_threshold": "0", "reward_type": "FlatBonus", "reward_value": "50",
                                             "status": "Active"}),
                (base + "/incentive/payouts", {"period_date": "2026-05-10"})]

    def counts(self):
        return [db.query(f"SELECT COUNT(*) c FROM {t}", one=True)["c"]
                for t in ("CustomerArcRates", "CustomerIncentiveSlabs", "CustomerIncentivePayouts")]

    def test_non_admin_gets_403_and_nothing_changes(self):
        for url, data in self.posts():
            self.assertEqual(self.staff.post(url, data=data).status_code, 403, url)
        self.assertEqual(self.counts(), [0, 0, 0])
        c = self.customer()
        self.assertEqual((c["ArcActive"], c["VolumeIncentiveActive"]), (0, 0))

    def test_admin_configures_edits_and_deactivates(self):
        for url, data in self.posts():
            self.assertEqual(self.admin.post(url, data=data).status_code, 302, url)
        self.assertEqual(self.counts(), [1, 1, 1])
        c = self.customer()
        self.assertEqual((c["ArcActive"], c["VolumeIncentiveActive"]), (1, 1))
        rid = db.query("SELECT Id FROM CustomerArcRates", one=True)["Id"]
        edit = {"contract_rate": "75", "min_qty": "2", "status": "Inactive"}
        self.assertEqual(self.staff.post(f"/customers/{self.cust}/arc/rates/{rid}", data=edit).status_code, 403)
        self.admin.post(f"/customers/{self.cust}/arc/rates/{rid}", data=edit)
        row = db.query("SELECT * FROM CustomerArcRates", one=True)
        self.assertEqual((row["ContractRate"], row["MinQty"], row["Status"]), (75, 2, "Inactive"))
        other = self.make_customer("Someone Else")
        self.assertEqual(self.admin.post(f"/customers/{other}/arc/rates/{rid}", data=edit).status_code, 404)

    def test_invalid_values_are_rejected(self):
        base = f"/customers/{self.cust}"
        self.admin.post(base + "/arc/rates", data={"product_id": self.prod, "contract_rate": "-1", "status": "Active"})
        self.admin.post(base + "/arc/rates", data={"product_id": self.prod, "contract_rate": "5", "status": "Active",
                                                   "valid_from": "2026-06-01", "valid_to": "2026-05-01"})
        self.admin.post(base + "/incentive/slabs", data={"min_threshold": "10", "max_threshold": "5",
                                                         "reward_type": "FlatBonus", "reward_value": "1", "status": "Active"})
        self.assertEqual(self.counts(), [0, 0, 0])

    def test_page_shows_forms_to_admin_and_only_badges_to_others(self):
        self.activate_arc()
        db.execute("UPDATE Customers SET VolumeIncentiveActive=1 WHERE CustomerID=?", (self.cust,))
        self.slab(1000, None, "PercentRebate", 2)
        url = f"/customers/{self.cust}/edit"
        admin = self.admin.get(url).data.decode()
        for text in ("ARC Active", "Incentive Active", "ARC pricing active", "Current Period Volume",
                     "Needed to reach next slab"):
            self.assertIn(text, admin)
        other = self.staff.get(url).data.decode()
        self.assertIn("ARC Active", other)
        self.assertIn("Incentive Active", other)
        for text in ("ARC pricing active", "Contract rate", "Current Period Volume", "/incentive/slabs"):
            self.assertNotIn(text, other)


class ArcPriceTests(Base):
    def api(self, qty=5, day=DAY):
        return self.staff.get(f"/api/product/{self.prod}?customer_id={self.cust}&date={day}&qty={qty}").get_json()

    def test_inactive_flag_means_standard_rates(self):
        self.activate_arc(on=False)
        self.assertEqual((self.api()["is_arc"], self.api()["ContractRate"]), (False, None))
        self.staff.post("/sales/new", data=self.sale_data(100))
        self.assertEqual(self.prices(), [100])

    def test_active_rate_respects_dates_min_qty_and_status(self):
        rid = self.activate_arc(min_qty=5)
        self.assertEqual((self.api()["is_arc"], self.api()["ContractRate"]), (True, 80))
        self.assertTrue(self.api(day="2026-04-01")["is_arc"])
        self.assertTrue(self.api(day="2026-06-30")["is_arc"])
        self.assertFalse(self.api(day="2026-03-31")["is_arc"])
        self.assertFalse(self.api(day="2026-07-01")["is_arc"])
        self.assertFalse(self.api(qty=4)["is_arc"])
        self.activate_arc(rate=70, min_qty=50)
        self.assertEqual(self.api(qty=60)["ContractRate"], 70)
        db.execute("UPDATE CustomerArcRates SET Status='Inactive' WHERE Id=?", (rid,))
        self.assertFalse(self.api()["is_arc"])

    def test_non_admin_cannot_alter_contract_rate(self):
        self.activate_arc()
        self.staff.post("/sales/new", data=self.sale_data(1))
        self.assertEqual(self.prices(), [80])

    def test_splitting_lines_does_not_dodge_min_qty(self):
        self.activate_arc(min_qty=10)
        self.staff.post("/sales/new", data=self.sale_data(1, qtys=(5, 5)))
        self.assertEqual(self.prices(), [80, 80])

    def test_typed_existing_name_is_locked_too(self):
        self.activate_arc()
        data = dict(self.sale_data(1), customer_id="")
        self.staff.post("/sales/new", data=data)
        self.assertEqual(self.prices(), [80])

    def test_admin_may_override_on_create_and_edit_but_non_admin_cannot_edit(self):
        self.activate_arc()
        self.admin.post("/sales/new", data=self.sale_data(95))
        self.assertEqual(self.prices(), [95])
        sid = db.query("SELECT MAX(SaleID) s FROM Sales", one=True)["s"]
        self.staff.post(f"/sales/{sid}/edit", data=self.sale_data(1))
        self.assertEqual(self.prices(), [95])
        self.admin.post(f"/sales/{sid}/edit", data=self.sale_data(90))
        self.assertEqual(self.prices(), [90])

    def test_non_admin_excel_import_is_locked(self):
        self.activate_arc()
        self.staff.post("/sales/import/confirm", data={
            "row_count": "1", "group_count": "1", "sale_date_0": DAY, "payment_status_0": "Unpaid",
            "customer_id_0": str(self.cust), "row_group_0": "0", "row_qty_0": "5", "row_rate_0": "1",
            "row_product_id_0": str(self.prod)})
        self.assertEqual(self.prices(), [80])

    def test_sale_form_has_arc_wiring(self):
        page = self.staff.get("/sales/new").data.decode()
        self.assertIn("arc-badge", page)
        self.assertIn("const isAdmin = false;", page)
        self.assertIn("const isAdmin = true;", self.admin.get("/sales/new").data.decode())


class IncentiveTests(Base):
    def setUp(self):
        super().setUp()
        db.execute("UPDATE Customers SET VolumeIncentiveActive=1 WHERE CustomerID=?", (self.cust,))

    def test_only_calculates_when_active(self):
        db.execute("UPDATE Customers SET VolumeIncentiveActive=0 WHERE CustomerID=?", (self.cust,))
        self.assertIsNone(self.progress())

    def test_turnover_slabs_and_next_gap(self):
        self.slab(1000, 4999.99, "PercentRebate", 2)
        self.slab(5000, None, "FlatBonus", 500)
        self.sale(3000, 30)
        self.sale(999, 9, status="Draft")
        self.sale(999, 9, status="Cancelled")
        self.sale(999, 9, sale_date="2026-04-30")
        p = self.progress()
        self.assertEqual((p["achieved"], p["earned"], p["gap"]), (3000, 60, 2000))
        self.sale(2000, 20, sale_date="2026-05-31")
        p = self.progress()
        self.assertEqual((p["achieved"], p["earned"], p["next_slab"], p["gap"]), (5000, 500, None, None))

    def test_quantity_metric_with_per_unit_reward(self):
        db.execute("UPDATE Customers SET IncentiveMetricType='Quantity' WHERE CustomerID=?", (self.cust,))
        self.slab(10, 99, "PerUnitAmount", 1.5)
        self.slab(100, None, "PerUnitAmount", 2)
        self.sale(500, 8)
        self.assertEqual((self.progress()["slab"], self.progress()["earned"], self.progress()["gap"]), (None, 0, 2))
        self.sale(500, 12)
        p = self.progress()
        self.assertEqual((p["achieved"], p["earned"], p["gap"]), (20, 30, 80))

    def test_branches_roll_up_only_when_enabled(self):
        branch = self.make_customer("Branch")
        db.execute("UPDATE Customers SET ParentCustomerID=? WHERE CustomerID=?", (self.cust, branch))
        self.slab(0, None, "PercentRebate", 10)
        self.sale(100, 1)
        self.sale(400, 4, cust=branch)
        url = f"/customers/{self.cust}/incentive/payouts"
        self.admin.post(url, data={"period_date": DAY})
        self.assertEqual(db.query("SELECT AchievedVolume v FROM CustomerIncentivePayouts", one=True)["v"], 100)
        db.execute("UPDATE Customers SET IncentiveIncludeBranches=1 WHERE CustomerID=?", (self.cust,))
        self.admin.post(url, data={"period_date": DAY})
        rows = db.query("SELECT * FROM CustomerIncentivePayouts")
        self.assertEqual([(r["AchievedVolume"], r["EarnedAmount"]) for r in rows], [(500, 50)])  # Pending replaced

    def test_period_bounds(self):
        self.assertEqual(pricing.period_bounds("Monthly", date(2028, 2, 3)),
                         (date(2028, 2, 1), date(2028, 2, 29), "2028-02"))
        self.assertEqual(pricing.period_bounds("Quarterly", date(2027, 2, 3)),
                         (date(2027, 1, 1), date(2027, 3, 31), "FY2026-27 Q4"))
        self.assertEqual(pricing.period_bounds("Annual", date(2027, 3, 31)),
                         (date(2026, 4, 1), date(2027, 3, 31), "FY2026-27"))

    def test_payout_lifecycle_never_pays_a_period_twice(self):
        self.slab(100, None, "FlatBonus", 50)
        self.sale(200, 2)
        base = f"/customers/{self.cust}/incentive/payouts"
        self.admin.post(base, data={"period_date": date.today().isoformat()})  # period still running
        self.assertIsNone(db.query("SELECT 1 FROM CustomerIncentivePayouts", one=True))
        self.admin.post(base, data={"period_date": DAY})
        row = db.query("SELECT * FROM CustomerIncentivePayouts", one=True)
        self.assertEqual((row["PeriodLabel"], row["EarnedAmount"], row["Status"]), ("2026-05", 50, "Pending"))
        advance = f"{base}/{row['Id']}/advance"
        self.assertEqual(self.staff.post(advance, data={"from_status": "Pending"}).status_code, 403)
        self.admin.post(advance, data={"from_status": "Pending"})
        self.admin.post(advance, data={"from_status": "Pending"})  # double click
        self.assertEqual(db.query("SELECT Status s FROM CustomerIncentivePayouts", one=True)["s"], "Approved")
        db.execute("UPDATE Customers SET IncentivePeriodType='Quarterly' WHERE CustomerID=?", (self.cust,))
        self.admin.post(base, data={"period_date": DAY})  # overlaps the approved month
        self.assertEqual(db.query("SELECT COUNT(*) c FROM CustomerIncentivePayouts", one=True)["c"], 1)
        self.admin.post(advance, data={"from_status": "Approved"})
        self.assertEqual(db.query("SELECT Status s FROM CustomerIncentivePayouts", one=True)["s"], "Settled")


class MergeAndMigrationTests(Base):
    def test_merging_a_customer_moves_pricing_switched_off(self):
        self.activate_arc()
        self.slab(0, None, "FlatBonus", 1)
        survivor = self.make_customer("Survivor")
        customer_dupes.merge_customers(survivor, self.cust)
        for table in ("CustomerArcRates", "CustomerIncentiveSlabs"):
            row = db.query(f"SELECT * FROM {table}", one=True)
            self.assertEqual((row["CustomerID"], row["Status"]), (survivor, "Inactive"))

    def test_old_merge_duplicates_route_still_works_with_pricing_rows(self):
        self.activate_arc()
        survivor = self.make_customer("Head Office")
        resp = self.admin.post("/customers/merge-duplicates",
                               data={"primary_id": survivor, "dup_id[]": [str(survivor), str(self.cust)]})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(db.query("SELECT CustomerID c FROM CustomerArcRates", one=True)["c"], survivor)

    def test_migration_adds_columns_to_an_old_database_and_reruns(self):
        for name, _ in migrate_customer_arc_and_incentives.COLUMNS:
            db.execute(f"ALTER TABLE Customers DROP COLUMN {name}")
        migrate_customer_arc_and_incentives.main()
        migrate_customer_arc_and_incentives.main()
        self.assertEqual(self.customer()["IncentivePeriodType"], "Monthly")
