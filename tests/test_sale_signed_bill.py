"""Signed paper-bill photo: upload, protected viewing, validation, replace, list badge."""
import io
import os
import tempfile
from unittest import mock

from tests.base import DBTestCase, appmod, db  # noqa: F401 - base must import first

JPG = b"\xff\xd8\xff\xe0" + b"jpeg-bytes" * 4
PNG = b"\x89PNG\r\n\x1a\n" + b"png-bytes" * 4


class SignedBillTests(DBTestCase):
    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {"DATA_DIR": tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.folder = os.path.join(tmp.name, "signed_bills")
        cust = self.make_customer()
        self.sid = db.execute("INSERT INTO Sales (InvoiceNumber, CustomerID, SaleDate) VALUES ('INV-1',?,'2026-11-10')",
                              (cust,))
        self.c = self.make_admin_client()

    def upload(self, data=JPG, name="bill.jpg", client=None):
        return (client or self.c).post(f"/sales/{self.sid}/signed-bill",
                                       data={"signed_bill": (io.BytesIO(data), name)},
                                       content_type="multipart/form-data", follow_redirects=True)

    def row(self):
        return db.query("SELECT * FROM Sales WHERE SaleID=?", (self.sid,), one=True)

    def files(self):
        return os.listdir(self.folder) if os.path.isdir(self.folder) else []

    def test_valid_upload_attaches_and_renders_preview_and_badge(self):
        for data, name in ((JPG, "bill.JPG"), (PNG, "bill.png")):
            page = self.upload(data, name).data
            path = self.row()["SignedBillPath"]
            self.assertTrue(path.startswith(f"{self.sid}_"))
            self.assertIsNotNone(self.row()["SignedBillUploadedAt"])
            self.assertIn(f"/sales/{self.sid}/signed-bill/image".encode(), page)
            self.assertIn(b'capture="environment"', page)
        self.assertIn(b"Signed bill attached", self.c.get("/sales").data)
        self.assertIn(b"INV-1", self.c.get("/sales?filter=signed").data)
        self.assertNotIn(b"INV-1", self.c.get("/sales?filter=unsigned").data)

    def test_image_served_to_logged_in_user_only(self):
        self.upload()
        url = f"/sales/{self.sid}/signed-bill/image"
        with self.c.get(url) as resp:
            self.assertEqual((resp.status_code, resp.data), (200, JPG))
        anon = appmod.app.test_client()
        resp = anon.get(url)
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login", resp.headers["Location"])
        self.upload(PNG, "x.png", client=anon)
        self.assertTrue(self.row()["SignedBillPath"].endswith(".jpg"))

    def test_invalid_files_rejected(self):
        for data, name in ((JPG, "virus.exe"), (b"hello", "notes.txt"), (b"not an image", "fake.jpg"),
                           (JPG + b"0" * (10 * 1024 * 1024), "huge.jpg")):
            self.upload(data, name)
            self.assertIsNone(self.row()["SignedBillPath"], name)
        self.assertEqual(self.files(), [])

    def test_replace_removes_old_file(self):
        self.upload()
        first = self.row()["SignedBillPath"]
        self.upload(PNG, "new.png")
        second = self.row()["SignedBillPath"]
        self.assertNotEqual(first, second)
        self.assertEqual(self.files(), [second])

    def test_no_photo_means_404(self):
        self.assertEqual(self.c.get(f"/sales/{self.sid}/signed-bill/image").status_code, 404)
