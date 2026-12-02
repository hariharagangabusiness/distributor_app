"""Google Maps links (customers, invoice) and the Paid / Un-paid invoice footer."""
from tests.base import DBTestCase, appmod, db  # noqa: F401 - base must import first

MAPS = b"https://www.google.com/maps?q="


class CustomerMapLinkTests(DBTestCase):
    def cust(self, lat, lng, name="C"):
        return db.execute("INSERT INTO Customers (CustomerName, Active, Latitude, Longitude) VALUES (?,1,?,?)",
                          (name, lat, lng))

    def test_list_and_form_show_link_only_with_coordinates(self):
        with_loc = self.cust(12.5, 77.5, "HasLoc")
        no_loc = self.cust(None, None, "NoLoc")
        c = self.make_admin_client()
        listing = c.get("/customers").data
        self.assertIn(MAPS + b"12.5,77.5", listing)
        self.assertEqual(listing.count(MAPS), 1)
        # The form's own JS (for freshly captured GPS) always contains one MAPS string; the server-
        # rendered saved-location link is the extra one.
        with_form = c.get(f"/customers/{with_loc}/edit").data
        self.assertIn(MAPS + b"12.5,77.5", with_form)
        self.assertEqual(with_form.count(MAPS), 2)
        self.assertEqual(c.get(f"/customers/{no_loc}/edit").data.count(MAPS), 1)

    def test_duplicate_review_link_only_with_coordinates(self):
        a, b = self.cust(12.5, 77.5, "A"), self.cust(None, None, "B")
        rid = db.execute("INSERT INTO CustomerDuplicateReviews (CustomerID, MatchedCustomerID) VALUES (?,?)", (a, b))
        page = self.make_admin_client().get(f"/customers/duplicate-reviews/{rid}").data
        self.assertEqual(page.count(MAPS), 1)
        self.assertIn(b'target="_blank" rel="noopener"', page)


class InvoiceLocationAndStatusTests(DBTestCase):
    def post_sale(self, client, cust, prod, paid, **extra):
        data = {"customer_id": str(cust), "customer_name": "", "customer_address": "", "customer_phone": "",
                "customer_zone": "North", "sale_date": "2026-11-10", "status": "Completed",
                "place_of_supply_code": "36", "payment_status": "Paid" if paid else "Unpaid",
                "payment_due_date": "", "cash_amount": "100" if paid else "0", "bank_amount": "0",
                "product_id[]": [str(prod)], "qty[]": ["1"], "unit_price[]": ["100"], "discount_amount[]": ["0"]}
        data.update(extra)
        client.post("/sales/new", data=data, follow_redirects=True)
        return db.query("SELECT * FROM Sales WHERE CustomerID=? ORDER BY SaleID DESC", (cust,), one=True)

    def test_location_stored_and_shown_on_invoice_and_pdf(self):
        cust, prod, c = self.make_customer(), self.make_product(), self.make_admin_client()
        sale = self.post_sale(c, cust, prod, True, sale_lat="12.9716", sale_lng="77.5946")
        self.assertEqual((sale["Latitude"], sale["Longitude"]), (12.9716, 77.5946))
        self.assertIn(MAPS + b"12.9716,77.5946", c.get(f"/sales/{sale['SaleID']}/invoice").data)
        self.assertEqual(c.get(f"/sales/{sale['SaleID']}/invoice.pdf").data[:4], b"%PDF")

    def test_invoice_without_location_has_no_map_link(self):
        cust, prod, c = self.make_customer(), self.make_product(), self.make_admin_client()
        sale = self.post_sale(c, cust, prod, True)
        self.assertIsNone(sale["Latitude"])
        self.assertNotIn(MAPS, c.get(f"/sales/{sale['SaleID']}/invoice").data)

    def test_edit_without_fix_keeps_captured_location(self):
        cust, prod, c = self.make_customer(), self.make_product(), self.make_admin_client()
        sale = self.post_sale(c, cust, prod, True, sale_lat="12.9716", sale_lng="77.5946")
        from blueprints.sales import log_sale_location
        log_sale_location(sale["SaleID"], None, "", "", "")
        row = db.query("SELECT Latitude FROM Sales WHERE SaleID=?", (sale["SaleID"],), one=True)
        self.assertEqual(row["Latitude"], 12.9716)

    def test_unpaid_is_red_then_paid_is_green_after_payment(self):
        cust, prod, c = self.make_customer(), self.make_product(), self.make_admin_client()
        sale = self.post_sale(c, cust, prod, False)
        sid = sale["SaleID"]
        page = c.get(f"/sales/{sid}/invoice").data
        self.assertIn(b'class="pay-status unpaid"', page)
        self.assertNotIn(b'class="pay-status paid"', page)
        c.post(f"/sales/{sid}/record-payment", data={"amount": "100", "method": "Cash"})
        page = c.get(f"/sales/{sid}/invoice").data
        self.assertIn(b'class="pay-status paid"', page)
        self.assertNotIn(b'class="pay-status unpaid"', page)

    def test_pdf_status_colors(self):
        from reportlab import rl_config
        rl_config.pageCompression, rl_config.useA85 = 0, 0  # make the PDF content stream searchable
        cust, prod, c = self.make_customer(), self.make_product(), self.make_admin_client()
        red, green = b".690196 0 .12549 RG", b".039216 .478431 .184314 RG"
        for paid, on, off in ((False, red, green), (True, green, red)):
            sale = self.post_sale(c, cust, prod, paid)
            pdf = c.get(f"/sales/{sale['SaleID']}/invoice.pdf").data
            self.assertIn(on, pdf)
            self.assertNotIn(off, pdf)
