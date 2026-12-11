import os
import re
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from werkzeug.security import generate_password_hash

from app import create_app, get_db, migrate_columns


class BITMOIMedTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database_path = os.path.join(self.temporary_directory.name, "test.sqlite3")
        self.app = create_app({
            "TESTING": True,
            "WTF_CSRF_ENABLED": False,
            "SECRET_KEY": "test-key-not-for-production",
            "DATABASE": self.database_path,
            "SESSION_COOKIE_SECURE": False,
        })
        self.client = self.app.test_client()
        with self.app.app_context():
            connection = get_db()
            timestamp = datetime.now(timezone.utc).isoformat()
            connection.execute(
                "INSERT INTO users (username, full_name, password_hash, role, active, "
                "created_at, updated_at) VALUES (?, ?, ?, ?, 1, ?, ?)",
                ("admin", "Test Administrator", generate_password_hash("test-password-123", method="scrypt"),
                 "Administrator", timestamp, timestamp),
            )
            connection.execute(
                "INSERT INTO users (username, full_name, password_hash, role, active, "
                "created_at, updated_at) VALUES (?, ?, ?, ?, 1, ?, ?)",
                ("cashier", "Test Cashier", generate_password_hash("cashier-password-123", method="scrypt"),
                 "Cashier / Dispenser", timestamp, timestamp),
            )
            connection.execute(
                "INSERT INTO users (username, full_name, password_hash, role, active, "
                "created_at, updated_at) VALUES (?, ?, ?, ?, 1, ?, ?)",
                ("pharmacist", "Test Pharmacist", generate_password_hash("pharmacist-password-123", method="scrypt"),
                 "Pharmacist", timestamp, timestamp),
            )
            connection.execute(
                "INSERT INTO medicines (sku, name, form_strength, category, reorder_level, "
                "unit_price, controlled, created_at, updated_at) VALUES "
                "('TEST-PCM', 'Test medicine', 'Tablet 500 mg', 'Analgesic', 2, 1000, 0, ?, ?)",
                (timestamp, timestamp),
            )
            self.medicine_id = connection.execute(
                "SELECT id FROM medicines WHERE sku = 'TEST-PCM'"
            ).fetchone()["id"]
            connection.execute(
                "INSERT INTO medicines (sku, name, form_strength, category, reorder_level, "
                "unit_price, controlled, created_at, updated_at) VALUES "
                "('TEST-CTRL', 'Restricted medicine', 'Tablet 5 mg', 'Controlled', 1, 2000, 1, ?, ?)",
                (timestamp, timestamp),
            )
            self.controlled_id = connection.execute(
                "SELECT id FROM medicines WHERE sku = 'TEST-CTRL'"
            ).fetchone()["id"]
            expiry_soon = (datetime.now().date() + timedelta(days=10)).isoformat()
            expiry_later = (datetime.now().date() + timedelta(days=60)).isoformat()
            for medicine_id, number, expiry, quantity in (
                (self.medicine_id, "SOON", expiry_soon, 2),
                (self.medicine_id, "LATER", expiry_later, 10),
                (self.controlled_id, "CTRL-1", expiry_later, 4),
            ):
                connection.execute(
                    "INSERT INTO batches (medicine_id, batch_number, expiry_date, quantity, "
                    "unit_cost, received_at) VALUES (?, ?, ?, ?, 400, ?)",
                    (medicine_id, number, expiry, quantity, timestamp),
                )
            connection.execute(
                "INSERT INTO patients (record_number, full_name, phone, notes, created_at, updated_at) "
                "VALUES ('PAT-TEST', 'Test Patient', '', 'Check allergies', ?, ?)",
                (timestamp, timestamp),
            )

    def tearDown(self):
        self.temporary_directory.cleanup()

    def test_configured_instance_path_is_used(self):
        with patch.dict(os.environ, {"BITMOI_INSTANCE_PATH": self.temporary_directory.name}):
            app = create_app({
                "TESTING": True,
                "WTF_CSRF_ENABLED": False,
                "SECRET_KEY": "test-key-not-for-production",
                "DATABASE": self.database_path,
                "SESSION_COOKIE_SECURE": False,
            })

        self.assertEqual(app.instance_path, self.temporary_directory.name)

    def sign_in(self, username="admin", password="test-password-123"):
        return self.client.post(
            "/login",
            data={"username": username, "password": password},
            follow_redirects=True,
        )

    def test_signed_out_users_cannot_open_inventory(self):
        response = self.client.get("/inventory")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])

    def test_admin_can_render_all_pharmacy_workflows(self):
        self.sign_in()
        paths = (
            "/", "/inventory", "/procurement", "/patients", "/dispensing",
            "/sales", "/controlled", "/adjustments", "/reports", "/messages", "/users",
        )
        for path in paths:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
        static_response = self.client.get("/static/pharmacy.css")
        self.assertEqual(static_response.status_code, 200)
        static_response.close()

    def test_existing_database_receives_prescription_column_migrations(self):
        legacy_path = os.path.join(self.temporary_directory.name, "legacy.sqlite3")
        connection = sqlite3.connect(legacy_path)
        connection.row_factory = sqlite3.Row
        connection.execute("CREATE TABLE sales (id INTEGER PRIMARY KEY)")
        connection.execute("CREATE TABLE sale_lines (id INTEGER PRIMARY KEY)")
        migrate_columns(connection)
        sales_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(sales)")
        }
        line_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(sale_lines)")
        }
        connection.close()
        self.assertIn("diagnosis", sales_columns)
        self.assertIn("prescriber_name", sales_columns)
        self.assertIn("instructions", line_columns)

    def test_cashier_cannot_access_user_or_controlled_register(self):
        self.sign_in("cashier", "cashier-password-123")
        self.assertEqual(self.client.get("/users").status_code, 403)
        self.assertEqual(self.client.get("/controlled").status_code, 403)
        response = self.client.post(
            "/medicines/save",
            data={
                "name": "Unauthorized edit", "sku": "NOPE", "form_strength": "Tablet",
                "category": "Test", "reorder_level": "1", "unit_price": "1",
            },
        )
        self.assertEqual(response.status_code, 403)

    def test_dispensing_uses_fefo_and_rejects_insufficient_stock(self):
        self.sign_in()
        response = self.client.post(
            "/dispensing/complete",
            data={
                "patient_id": "1",
                "prescription_reference": "",
                "payment_method": "Cash",
                "discount": "0",
                "medicine_id": [str(self.medicine_id)],
                "quantity": ["3"],
                "instructions": ["Take as directed"],
            },
        )
        self.assertEqual(response.status_code, 302)
        with self.app.app_context():
            connection = get_db()
            quantities = {
                row["batch_number"]: row["quantity"]
                for row in connection.execute(
                    "SELECT batch_number, quantity FROM batches WHERE medicine_id = ?",
                    (self.medicine_id,),
                )
            }
            self.assertEqual(quantities, {"SOON": 0, "LATER": 9})
            allocations = connection.execute(
                "SELECT b.batch_number, sa.quantity FROM sale_allocations sa "
                "JOIN batches b ON b.id = sa.batch_id ORDER BY sa.id"
            ).fetchall()
            self.assertEqual([(row["batch_number"], row["quantity"]) for row in allocations], [("SOON", 2), ("LATER", 1)])

        rejected = self.client.post(
            "/dispensing/complete",
            data={
                "patient_id": "1", "payment_method": "Cash", "discount": "0",
                "medicine_id": [str(self.medicine_id)], "quantity": ["100"],
            },
            follow_redirects=True,
        )
        self.assertIn(b"Insufficient stock", rejected.data)

    def test_dashboard_records_staff_for_completed_sales(self):
        self.sign_in()
        self.client.post(
            "/dispensing/complete",
            data={
                "patient_id": "1", "payment_method": "Cash", "discount": "0",
                "medicine_id": [str(self.medicine_id)], "quantity": ["1"],
            },
        )
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Test Administrator", response.data)
        patient_page = self.client.get("/patients")
        self.assertIn(b"Test medicine", patient_page.data)

    def test_repeated_failed_signins_are_temporarily_locked(self):
        for _attempt in range(5):
            self.client.post("/login", data={"username": "admin", "password": "wrong-password"})
        response = self.client.post(
            "/login", data={"username": "admin", "password": "wrong-password"}
        )
        self.assertEqual(response.status_code, 429)

    def test_controlled_dispensing_is_enforced_server_side(self):
        self.sign_in("cashier", "cashier-password-123")
        response = self.client.post(
            "/dispensing/complete",
            data={
                "patient_id": "1", "prescription_reference": "RX-TEST",
                "payment_method": "Cash", "discount": "0",
                "medicine_id": [str(self.controlled_id)], "quantity": ["1"],
                "instructions": ["Take one tablet as prescribed"],
            },
            follow_redirects=True,
        )
        self.assertIn(b"authorized pharmacist", response.data)
        with self.app.app_context():
            remaining = get_db().execute(
                "SELECT quantity FROM batches WHERE medicine_id = ?", (self.controlled_id,)
            ).fetchone()["quantity"]
            self.assertEqual(remaining, 4)

    def test_authorized_pharmacist_can_dispense_controlled_item_with_reference(self):
        self.sign_in("pharmacist", "pharmacist-password-123")
        response = self.client.post(
            "/dispensing/complete",
            data={
                "patient_id": "1", "prescription_reference": "RX-TEST-01",
                "payment_method": "Cash", "discount": "0",
                "medicine_id": [str(self.controlled_id)], "quantity": ["1"],
                "instructions": ["Take one tablet as prescribed"],
            },
        )
        self.assertEqual(response.status_code, 302)
        with self.app.app_context():
            connection = get_db()
            remaining = connection.execute(
                "SELECT quantity FROM batches WHERE medicine_id = ?", (self.controlled_id,)
            ).fetchone()["quantity"]
            movement = connection.execute(
                "SELECT notes FROM stock_movements WHERE medicine_id = ? AND movement_type = 'Dispense'",
                (self.controlled_id,),
            ).fetchone()
            self.assertEqual(remaining, 3)
            self.assertEqual(movement["notes"], "RX-TEST-01")

    def test_multi_line_prescription_saves_directions_and_prints_form(self):
        self.sign_in()
        response = self.client.post(
            "/dispensing/complete",
            data={
                "patient_id": "1",
                "prescription_reference": "RX-MULTI-01",
                "diagnosis": "Diagnosis from prescriber",
                "prescriber_name": "Dr Test",
                "payment_method": "Cash",
                "discount": "0",
                "medicine_id": [str(self.medicine_id), str(self.medicine_id)],
                "quantity": ["1", "1"],
                "instructions": ["Take one tablet in the morning", "Take one tablet at night"],
            },
        )
        self.assertEqual(response.status_code, 302)
        with self.app.app_context():
            connection = get_db()
            sale = connection.execute(
                "SELECT receipt_number, diagnosis, prescriber_name FROM sales "
                "WHERE prescription_reference = 'RX-MULTI-01'"
            ).fetchone()
            self.assertEqual(sale["diagnosis"], "Diagnosis from prescriber")
            self.assertEqual(sale["prescriber_name"], "Dr Test")
            lines = connection.execute(
                "SELECT quantity, instructions FROM sale_lines WHERE sale_id = "
                "(SELECT id FROM sales WHERE prescription_reference = 'RX-MULTI-01') ORDER BY id"
            ).fetchall()
            self.assertEqual(
                [(line["quantity"], line["instructions"]) for line in lines],
                [(1, "Take one tablet in the morning"), (1, "Take one tablet at night")],
            )
            receipt_number = sale["receipt_number"]

        form_response = self.client.get(f"/sales/{receipt_number}/prescription")
        self.assertEqual(form_response.status_code, 200)
        self.assertIn(b"Diagnosis from prescriber", form_response.data)
        self.assertIn(b"Take one tablet in the morning", form_response.data)
        self.assertIn(b"Take one tablet at night", form_response.data)
        receipt_response = self.client.get(f"/sales/{receipt_number}")
        self.assertEqual(receipt_response.status_code, 200)
        self.assertIn(b"Diagnosis from prescriber", receipt_response.data)

    def test_prescription_requires_directions_for_each_line(self):
        self.sign_in()
        response = self.client.post(
            "/dispensing/complete",
            data={
                "patient_id": "1",
                "prescription_reference": "RX-REQUIRED",
                "payment_method": "Cash",
                "medicine_id": [str(self.medicine_id)],
                "quantity": ["1"],
                "instructions": [""],
            },
            follow_redirects=True,
        )
        self.assertIn(b"Enter dispensing instructions for every medicine", response.data)
        with self.app.app_context():
            remaining = get_db().execute(
                "SELECT SUM(quantity) FROM batches WHERE medicine_id = ?", (self.medicine_id,)
            ).fetchone()[0]
            self.assertEqual(remaining, 12)

    def test_staff_messages_are_private_and_audited(self):
        self.sign_in()
        sent = self.client.post(
            "/messages/send",
            data={
                "recipient_id": "2",
                "subject": "Shift handover",
                "body": "Please review the delivery log.",
            },
        )
        self.assertEqual(sent.status_code, 302)
        with self.app.app_context():
            connection = get_db()
            message = connection.execute(
                "SELECT id, read_at FROM staff_messages WHERE subject = 'Shift handover'"
            ).fetchone()
            message_id = message["id"]
            self.assertIsNone(message["read_at"])
            audit_send = connection.execute(
                "SELECT COUNT(*) FROM audit_log WHERE action = 'Staff message sent' AND entity_id = ?",
                (str(message_id),),
            ).fetchone()[0]
            self.assertEqual(audit_send, 1)

        self.assertEqual(self.client.post(f"/messages/{message_id}/read").status_code, 404)
        self.client.post("/logout")
        self.sign_in("cashier", "cashier-password-123")
        inbox = self.client.get("/messages")
        self.assertIn(b"Shift handover", inbox.data)
        self.assertIn(b"Please review the delivery log.", inbox.data)
        self.assertEqual(self.client.post(f"/messages/{message_id}/read").status_code, 302)
        with self.app.app_context():
            connection = get_db()
            self.assertIsNotNone(connection.execute(
                "SELECT read_at FROM staff_messages WHERE id = ?", (message_id,)
            ).fetchone()["read_at"])
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM audit_log WHERE action = 'Staff message read' AND entity_id = ?",
                (str(message_id),),
            ).fetchone()[0], 1)

    def test_staff_account_requires_password_change_on_first_sign_in(self):
        self.sign_in()
        created = self.client.post(
            "/users/save",
            data={
                "username": "newstaff",
                "full_name": "Test Pharmacist",
                "role": "Pharmacist",
                "active": "1",
                "temporary_password": "temporary-pass-123",
            },
            follow_redirects=True,
        )
        self.assertIn(b"Account information saved", created.data)
        self.client.post("/logout")
        response = self.client.post(
            "/login",
            data={"username": "newstaff", "password": "temporary-pass-123"},
            follow_redirects=True,
        )
        self.assertIn(b"Change your password", response.data)
        self.assertEqual(self.client.get("/inventory").status_code, 302)
        self.assertEqual(self.client.get("/messages").status_code, 302)
        changed = self.client.post(
            "/account/password",
            data={
                "old_password": "temporary-pass-123",
                "new_password": "my-new-secure-password",
                "confirm_password": "my-new-secure-password",
            },
            follow_redirects=True,
        )
        self.assertIn(b"Password updated", changed.data)
        self.assertEqual(self.client.get("/inventory").status_code, 200)

    def test_csrf_protects_post_routes(self):
        csrf_app = create_app({
            "TESTING": True,
            "WTF_CSRF_ENABLED": True,
            "SECRET_KEY": "test-key-not-for-production",
            "DATABASE": os.path.join(self.temporary_directory.name, "csrf.sqlite3"),
            "SESSION_COOKIE_SECURE": False,
        })
        response = csrf_app.test_client().post(
            "/login", data={"username": "nobody", "password": "anything"}
        )
        self.assertEqual(response.status_code, 400)

    def test_login_post_accepts_a_valid_csrf_token(self):
        csrf_app = create_app({
            "TESTING": True,
            "WTF_CSRF_ENABLED": True,
            "WTF_CSRF_TIME_LIMIT": 7200,
            "SECRET_KEY": "test-key-not-for-production",
            "DATABASE": os.path.join(self.temporary_directory.name, "csrf-valid.sqlite3"),
            "SESSION_COOKIE_SECURE": False,
        })
        with csrf_app.app_context():
            timestamp = datetime.now(timezone.utc).isoformat()
            get_db().execute(
                "INSERT INTO users (username, full_name, password_hash, role, active, "
                "created_at, updated_at) VALUES (?, ?, ?, ?, 1, ?, ?)",
                ("admin", "Test Administrator", generate_password_hash("test-password-123", method="scrypt"),
                 "Administrator", timestamp, timestamp),
            )
        client = csrf_app.test_client()
        login_page = client.get("/login")
        match = re.search(rb'name="csrf_token" value="([^"]+)"', login_page.data)
        self.assertIsNotNone(match)
        response = client.post(
            "/login",
            data={
                "username": "admin",
                "password": "test-password-123",
                "csrf_token": match.group(1).decode(),
            },
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Test Administrator", response.data)


if __name__ == "__main__":
    unittest.main()
