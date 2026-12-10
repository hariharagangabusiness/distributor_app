"""WhatsApp message template (Settings) and the "Send PDF on WhatsApp" buttons."""
from datetime import date, timedelta

from tests.base import DBTestCase, appmod, db

SETTINGS = {k: "" for k in (
    "company_name", "gstin", "pan", "address", "city", "state_code", "pincode", "phone", "email",
    "bank_name", "bank_account_name", "bank_account_number", "bank_ifsc", "bank_branch",
    "invoice_prefix", "invoice_terms")}
TEMPLATE = ("{company_name}|{customer_name}|{invoice_no}|{invoice_date}|{total_amount}|{received_amount}|"
            "{balance_due}|{followup_count}|{payment_history}|{unknown}")


class WhatsAppShareTests(DBTestCase):
    def setUp(self):
        super().setUp()
        self.client = self.make_admin_client()
        self.cust = self.make_customer('Share "Quote" Co')
        db.execute("UPDATE Customers SET Phone='9876543210' WHERE CustomerID=?", (self.cust,))
        self.sale_date = date.today() - timedelta(days=20)
        self.sid = db.execute("""INSERT INTO Sales (InvoiceNumber, CustomerID, SaleDate, Status, TotalAmount,
                    AmountReceived, TaxableAmount) VALUES ('INV/9', ?, ?, 'Completed', 1180, 300, 1000)""",
                              (self.cust, self.sale_date.isoformat()))

    def save(self, template):
        return self.client.post("/settings", follow_redirects=True,
                                data=dict(SETTINGS, company_name="Acme", whatsapp_message_template=template))

    def stored(self):
        return db.query("SELECT WhatsAppMessageTemplate AS t FROM CompanySettings WHERE SettingsID=1", one=True)["t"]

    def test_saved_template_fills_every_placeholder_without_links(self):
        self.save(TEMPLATE)
        self.assertEqual(self.stored(), TEMPLATE)
        msg = appmod._ar_reminder_message(
            "X {balance_due}", 700, "INV/9", 20, followup_no=2,
            sale={"SaleDate": "2026-01-05", "TotalAmount": 1180, "AmountReceived": 300},
            payments=[("2026-01-06", 300, "UPI")])
        self.assertEqual(msg, "Acme|X {balance_due}|INV/9|05-01-2026|1,180.00|300.00|700.00|2|"
                              "06-01-2026 ₹300.00 (UPI)|{unknown}")
        self.assertNotIn("http", msg)

    def test_template_with_a_link_is_refused_and_blank_restores_default(self):
        self.save("Hi {customer_name}")
        self.assertIn(b"template not saved", self.save("Pay at https://example.com").data)
        self.assertEqual(self.stored(), "Hi {customer_name}")
        self.save("")
        self.assertIsNone(self.stored())

    def test_non_admin_cannot_change_the_template(self):
        self.save("Hi {customer_name}")
        db.execute("INSERT OR REPLACE INTO RoleTabPermissions (Role, TabKey, Allowed) VALUES ('Manager','settings',1)")
        self.make_role_client("Manager").post("/settings", data=dict(SETTINGS, whatsapp_message_template="Changed"))
        self.assertEqual(self.stored(), "Hi {customer_name}")

    def test_invoice_page_and_ar_row_render_the_send_pdf_button(self):
        self.save("Hi {customer_name}, {invoice_no}")
        for url in (f"/sales/{self.sid}/invoice", "/reports/accounts-receivable?view=invoices"):
            html = self.client.get(url).data.decode()
            self.assertIn("Send PDF on WhatsApp</button>", html, url)
            self.assertIn(f'data-pdf-url="/sales/{self.sid}/invoice.pdf"', html, url)
            self.assertIn('data-phone="919876543210"', html, url)
            self.assertIn('data-message="Hi Share &#34;Quote&#34; Co, INV/9"', html, url)

    def test_no_button_without_a_phone(self):
        db.execute("UPDATE Customers SET Phone='' WHERE CustomerID=?", (self.cust,))
        self.assertNotIn(b"Send PDF on WhatsApp", self.client.get(f"/sales/{self.sid}/invoice").data)
