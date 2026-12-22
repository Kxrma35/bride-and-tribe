"""Run from backend/: .venv/bin/python -m unittest discover tests"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.update(
    DB_DIR=tempfile.mkdtemp(), DATABASE_URL="", JWT_SECRET="test-secret-that-is-long-enough-123",
    ADMIN_PASSWORD="staff", PAYMENTS_ENABLED="false", RESEND_API_KEY="", ALERT_EMAIL="",
)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app as site  # noqa: E402

BRIDE = {"name": "Wanjiku", "phone": "0712345678", "date": "2099-01-10", "time": "10:00 AM"}


class InlineThread:
    """Runs the work at once, so tests can see the result."""

    def __init__(self, target, args):
        self.start = lambda: target(*args)


class BookingTests(unittest.TestCase):
    def setUp(self):
        self.client = site.app.test_client()
        db = site.get_db()
        db.execute("DELETE FROM orders")
        db.execute("DELETE FROM appointments")
        db.commit()
        db.close()

    def bookings(self):
        token = self.client.post("/api/admin/login", json={"password": "staff"}).get_json()["token"]
        res = self.client.get("/api/admin/bookings", headers={"Authorization": f"Bearer {token}"})
        return res.get_json()["bookings"]

    def test_request_reaches_staff_page(self):
        self.assertEqual(self.client.post("/api/bookings", json=BRIDE).status_code, 201)
        [booking] = self.bookings()
        self.assertEqual((booking["name"], booking["status"]), ("Wanjiku", "requested"))
        self.assertIsNone(booking["payment"])
        self.assertTrue(booking["created_at"].endswith("Z"))

    def test_bad_requests_save_nothing(self):
        for change in ({"phone": "12"}, {"name": ""}, {"date": "2020-01-01"}, {"date": "soon"}):
            res = self.client.post("/api/bookings", json={**BRIDE, **change})
            self.assertEqual(res.status_code, 400, change)
        self.assertEqual(self.client.post("/api/bookings", json=[1]).status_code, 400)
        self.assertEqual(self.bookings(), [])

    def request_with_alerts(self, booking, **post):
        settings = {"RESEND_API_KEY": "re_test", "ALERT_EMAIL": "staff@example.com"}
        with mock.patch.dict(os.environ, settings), \
             mock.patch.object(site.notify, "Thread", InlineThread), \
             mock.patch.object(site.notify.requests, "post", **post) as sent:
            return self.client.post("/api/bookings", json=booking), sent

    def test_request_emails_the_staff(self):
        res, sent = self.request_with_alerts({**BRIDE, "name": "Wanjiku\nKamau"})
        self.assertEqual(res.status_code, 201)
        email = sent.call_args.kwargs["json"]
        self.assertEqual(email["to"], ["staff@example.com"])
        self.assertEqual(email["subject"], "New appointment request: Wanjiku Kamau")
        self.assertIn("0712345678", email["text"])

    def test_bad_request_sends_no_email(self):
        _, sent = self.request_with_alerts({**BRIDE, "phone": "12"})
        sent.assert_not_called()

    def test_email_failure_keeps_the_booking(self):
        failure = site.notify.requests.ConnectionError("offline")
        with self.assertLogs("notify", "ERROR"):
            res, _ = self.request_with_alerts(BRIDE, side_effect=failure)
        self.assertEqual(res.status_code, 201)
        self.assertEqual(len(self.bookings()), 1)

    def test_payments_are_off_by_default(self):
        self.assertEqual(self.client.get("/api/config").get_json(), {"payments": False})
        self.assertEqual(self.client.post("/api/bookings/pay", json=BRIDE).status_code, 503)

    def test_paid_booking_is_confirmed(self):
        with mock.patch.object(site, "PAYMENTS_ENABLED", True), \
             mock.patch.object(site.mpesa, "stk_push", return_value={"CheckoutRequestID": "ws_1"}), \
             mock.patch.object(site.mpesa, "stk_query", return_value={"ResultCode": "0"}):
            order = self.client.post("/api/bookings/pay", json=BRIDE).get_json()
            res = self.client.get(f"/api/bookings/status/{order['orderId']}")
        self.assertEqual(res.get_json()["order"]["status"], "paid")
        [booking] = self.bookings()
        self.assertEqual((booking["status"], booking["payment"]), ("confirmed", "paid"))

    def test_staff_page_needs_sign_in(self):
        self.assertEqual(self.client.get("/api/admin/bookings").status_code, 401)

    def test_pages_are_served(self):
        for path in ("/", "/admin.html", "/tailwind.css", "/js/script.js"):
            with self.client.get(path) as res:
                self.assertEqual(res.status_code, 200, path)


if __name__ == "__main__":
    unittest.main()
