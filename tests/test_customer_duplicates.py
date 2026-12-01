"""Sale-location capture on customers, configurable-radius + partial-name duplicate detection,
and the duplicate review / merge workflow."""
from tests.base import DBTestCase, appmod, db  # noqa: F401 - base must import first

from core import customer_dupes

BASE_LAT, BASE_LNG = 12.971600, 77.594600
M = 0.000009  # ~1 metre of latitude, in degrees

SETTINGS_FORM = {
    "company_name": "Test Co", "gstin": "", "pan": "", "address": "", "city": "", "state_code": "36",
    "pincode": "", "phone": "", "email": "", "bank_name": "", "bank_account_name": "",
    "bank_account_number": "", "bank_ifsc": "", "bank_branch": "", "invoice_prefix": "INV",
    "invoice_terms": "", "credit_control_mode": "Informational", "credit_block_days": "0",
}


class Base(DBTestCase):
    def sale_at(self, client, cust, dlat_m=0.0):
        prod = getattr(self, "_prod", None) or self.make_product()
        self._prod = prod
        return client.post("/sales/new", data={
            "customer_id": str(cust), "customer_name": "", "customer_address": "", "customer_phone": "",
            "customer_zone": "North", "sale_date": "2026-11-10", "status": "Completed",
            "place_of_supply_code": "36", "payment_status": "Paid", "payment_due_date": "",
            "cash_amount": "100", "bank_amount": "0", "product_id[]": [str(prod)], "qty[]": ["1"],
            "unit_price[]": ["100"], "discount_amount[]": ["0"],
            "sale_lat": str(BASE_LAT + dlat_m * M), "sale_lng": str(BASE_LNG), "sale_accuracy": "5",
        }, follow_redirects=True)

    def place(self, cust, dlat_m=0.0):
        db.execute("UPDATE Customers SET Latitude=?, Longitude=? WHERE CustomerID=?",
                   (BASE_LAT + dlat_m * M, BASE_LNG, cust))

    def pending(self):
        return db.query("SELECT * FROM CustomerDuplicateReviews WHERE Status='pending'")


class RadiusSettingTests(Base):
    def test_default_radius_is_one_meter(self):
        self.assertEqual(customer_dupes.get_radius_meters(), 1.0)

    def test_admin_can_set_decimal_radius(self):
        client = self.make_admin_client()
        resp = client.post("/settings", data={**SETTINGS_FORM, "customer_duplicate_radius_meters": "0.5"})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(customer_dupes.get_radius_meters(), 0.5)

    def test_non_positive_or_junk_radius_keeps_current_value(self):
        client = self.make_admin_client()
        for bad in ("0", "-3", "abc"):
            client.post("/settings", data={**SETTINGS_FORM, "customer_duplicate_radius_meters": bad})
            self.assertEqual(customer_dupes.get_radius_meters(), 1.0, bad)

    def test_non_admin_cannot_change_radius_or_open_review_screens(self):
        client = self.make_role_client("Staff")
        client.post("/settings", data={**SETTINGS_FORM, "customer_duplicate_radius_meters": "9"})
        self.assertEqual(customer_dupes.get_radius_meters(), 1.0)
        resp = client.get("/customers/duplicate-reviews")
        self.assertEqual(resp.status_code, 302)


class DetectionTests(Base):
    def setUp(self):
        super().setUp()
        self.a = self.make_customer("Sri Sai Traders")
        self.b = self.make_customer("Sai Kirana")
        self.place(self.b)

    def test_sale_stamps_location_on_customer(self):
        c = self.make_customer("Lonely Store")
        self.sale_at(self.make_admin_client(), c)
        row = db.query("SELECT Latitude, Longitude FROM Customers WHERE CustomerID=?", (c,), one=True)
        self.assertAlmostEqual(row["Latitude"], BASE_LAT, places=6)

    def test_within_default_radius_and_shared_word_is_flagged(self):
        self.sale_at(self.make_admin_client(), self.a, dlat_m=0.5)
        rows = self.pending()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["MatchedCustomerID"], self.b)
        self.assertEqual(rows[0]["MatchedTerm"], "sai")

    def test_three_meters_not_flagged_at_default_but_flagged_at_five(self):
        client = self.make_admin_client()
        self.sale_at(client, self.a, dlat_m=3.0)
        self.assertEqual(len(self.pending()), 0)
        db.execute("UPDATE CompanySettings SET CustomerDuplicateRadiusMeters=5.0 WHERE SettingsID=1")
        self.sale_at(client, self.a, dlat_m=3.0)
        self.assertEqual(len(self.pending()), 1)

    def test_nearby_but_unrelated_name_is_not_flagged(self):
        c = self.make_customer("Zenith Electronics")
        self.sale_at(self.make_admin_client(), c, dlat_m=0.5)
        self.assertEqual(len(self.pending()), 0)

    def test_repeat_sale_does_not_duplicate_the_pending_review(self):
        client = self.make_admin_client()
        self.sale_at(client, self.a, dlat_m=0.5)
        self.sale_at(client, self.a, dlat_m=0.5)
        self.assertEqual(len(self.pending()), 1)

    def test_admin_sees_review_link_in_flash(self):
        client = self.make_admin_client()
        self.sale_at(client, self.a, dlat_m=0.5)  # lands on the receipt page, which has no flash area
        resp = client.get("/customers")  # the next normal page shows the queued flash
        self.assertIn(b"/customers/duplicate-reviews", resp.data)

    def test_name_matching_rules(self):
        m = customer_dupes.names_partially_match
        self.assertTrue(m("Sai Phani Kirana", "sai phani"))
        self.assertTrue(m("Ravi Stores", "New Ravi-Mart"))
        self.assertFalse(m("Alpha", "Beta"))


class MergeTests(Base):
    def setUp(self):
        super().setUp()
        self.keep = self.make_customer("Sai Traders")
        self.dup = self.make_customer("Sai Traders (new)")
        db.execute("UPDATE Customers SET Phone='9999999999' WHERE CustomerID=?", (self.dup,))
        self.place(self.keep)
        self.client = self.make_admin_client()
        self.sale_at(self.client, self.dup, dlat_m=0.2)
        self.review = self.pending()[0]

    def test_review_page_shows_both_sides(self):
        html = self.client.get(f"/customers/duplicate-reviews/{self.review['ReviewID']}").data.decode()
        self.assertIn("Sai Traders", html)
        self.assertIn("Sai Traders (new)", html)

    def test_merge_moves_sales_and_dues_and_backfills(self):
        db.execute("INSERT INTO ARReminderLog (CustomerID, Channel) VALUES (?, 'Call')", (self.dup,))
        db.execute("INSERT INTO ARReminderNotes (CustomerID, Note) VALUES (?, 'n')", (self.dup,))
        resp = self.client.post(f"/customers/duplicate-reviews/{self.review['ReviewID']}/merge",
                                data={"survivor_id": str(self.keep)})
        self.assertEqual(resp.status_code, 302)
        count = lambda t, c: db.query(f"SELECT COUNT(*) c FROM {t} WHERE CustomerID=?", (c,), one=True)["c"]
        self.assertEqual(count("Sales", self.keep), 1)
        self.assertEqual(count("Sales", self.dup), 0)
        self.assertEqual(count("ARReminderLog", self.keep), 1)
        self.assertEqual(count("ARReminderNotes", self.keep), 1)
        surv = db.query("SELECT * FROM Customers WHERE CustomerID=?", (self.keep,), one=True)
        self.assertEqual(surv["Phone"], "9999999999")
        self.assertEqual(db.query("SELECT Active FROM Customers WHERE CustomerID=?", (self.dup,), one=True)["Active"], 0)
        self.assertEqual(db.query("SELECT Status FROM CustomerDuplicateReviews WHERE ReviewID=?",
                                  (self.review["ReviewID"],), one=True)["Status"], "merged")

    def test_merge_carries_balance_due(self):
        db.execute("UPDATE Sales SET AmountReceived=0 WHERE CustomerID=?", (self.dup,))
        before = customer_dupes.customer_stats(self.dup)["balance_due"]
        self.assertGreater(before, 0)
        self.client.post(f"/customers/duplicate-reviews/{self.review['ReviewID']}/merge",
                         data={"survivor_id": str(self.keep)})
        self.assertEqual(customer_dupes.customer_stats(self.keep)["balance_due"], before)

    def test_dismiss_marks_review_dismissed(self):
        self.client.post(f"/customers/duplicate-reviews/{self.review['ReviewID']}/dismiss")
        self.assertEqual(len(self.pending()), 0)
        self.assertEqual(db.query("SELECT Status FROM CustomerDuplicateReviews", one=True)["Status"], "dismissed")


class PhoneMatchTests(Base):
    def mk(self, name, phone):
        c = self.make_customer(name)
        db.execute("UPDATE Customers SET Phone=? WHERE CustomerID=?", (phone, c))
        return c

    def test_normalize_phone(self):
        n = customer_dupes.normalize_phone
        self.assertEqual(n("+91 98765-43210"), "9876543210")
        self.assertEqual(n("09876543210"), "9876543210")
        for bad in ("", None, "  ", "12345", "abc"):
            self.assertIsNone(n(bad))

    def test_same_phone_flags_without_gps(self):
        self.mk("Alpha Stores", "9876543210")
        b = self.mk("Zenith Mart", "+91 98765-43210")
        self.assertEqual(len(customer_dupes.capture_customer_location(b, None, None, None)), 1)
        row = self.pending()[0]
        self.assertEqual(row["MatchReason"], "phone")
        self.assertIsNone(row["DistanceMeters"])

    def test_review_page_shows_phone_reason(self):
        self.mk("Alpha Stores", "9876543210")
        b = self.mk("Zenith Mart", "09876543210")
        customer_dupes.capture_customer_location(b, None, None, None)
        client = self.make_admin_client()
        rid = self.pending()[0]["ReviewID"]
        self.assertIn(b"same phone number", client.get(f"/customers/duplicate-reviews/{rid}").data)
        self.assertIn(b"Phone match", client.get("/customers/duplicate-reviews").data)

    def test_blank_or_invalid_phones_do_not_match(self):
        self.mk("Alpha Stores", "")
        b = self.mk("Zenith Mart", "")
        self.mk("Other", "12345")
        c = self.mk("Another", "12345")
        self.assertEqual(customer_dupes.capture_customer_location(b, None, None, None), [])
        self.assertEqual(customer_dupes.capture_customer_location(c, None, None, None), [])
        self.assertEqual(len(self.pending()), 0)
