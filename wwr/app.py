import hashlib
import os
import secrets
import sqlite3
import uuid
from datetime import date, datetime, timedelta, timezone
from functools import wraps
from getpass import getpass

import click
from flask import (
    Flask,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_wtf.csrf import CSRFProtect
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash


UGANDA_TZ = timezone(timedelta(hours=3))
ROLES = (
    "Administrator",
    "Manager",
    "Pharmacist",
    "Inventory / Procurement Clerk",
    "Cashier / Dispenser",
)
PAYMENT_METHODS = ("Cash", "Mobile Money", "Card", "Insurance")
ADJUSTMENT_TYPES = {
    "Count gain": 1,
    "Supplier return": -1,
    "Damage / loss": -1,
    "Expiry write-off": -1,
    "Count loss": -1,
}

PERMISSIONS = {
    "Administrator": {
        "dashboard.read", "inventory.read", "inventory.write", "procurement.read",
        "procurement.write", "dispensing.read", "dispensing.write", "sales.read",
        "patients.read", "patients.write", "controlled.read", "adjustments.read",
        "adjustments.write", "reports.read", "users.read", "users.write", "audit.read",
        "messages.read", "messages.write",
    },
    "Manager": {
        "dashboard.read", "inventory.read", "inventory.write", "procurement.read",
        "procurement.write", "dispensing.read", "dispensing.write", "sales.read",
        "patients.read", "patients.write", "controlled.read", "adjustments.read",
        "adjustments.write", "reports.read", "users.read", "audit.read",
        "messages.read", "messages.write",
    },
    "Pharmacist": {
        "dashboard.read", "inventory.read", "dispensing.read", "dispensing.write",
        "sales.read", "patients.read", "patients.write", "controlled.read", "reports.read",
        "messages.read", "messages.write",
    },
    "Inventory / Procurement Clerk": {
        "dashboard.read", "inventory.read", "inventory.write", "procurement.read",
        "procurement.write", "adjustments.read", "adjustments.write", "reports.read",
        "messages.read", "messages.write",
    },
    "Cashier / Dispenser": {
        "dashboard.read", "inventory.read", "dispensing.read", "dispensing.write",
        "sales.read", "patients.read", "patients.write",
        "messages.read", "messages.write",
    },
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    full_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    must_change_password INTEGER NOT NULL DEFAULT 0 CHECK (must_change_password IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS login_attempts (
    attempt_key TEXT PRIMARY KEY,
    failures INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS medicines (
    id INTEGER PRIMARY KEY,
    sku TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name TEXT NOT NULL,
    form_strength TEXT NOT NULL,
    category TEXT NOT NULL,
    reorder_level INTEGER NOT NULL DEFAULT 0 CHECK (reorder_level >= 0),
    unit_price INTEGER NOT NULL CHECK (unit_price >= 0),
    controlled INTEGER NOT NULL DEFAULT 0 CHECK (controlled IN (0, 1)),
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS suppliers (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    contact TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS patients (
    id INTEGER PRIMARY KEY,
    record_number TEXT NOT NULL UNIQUE COLLATE NOCASE,
    full_name TEXT NOT NULL,
    phone TEXT NOT NULL DEFAULT '',
    date_of_birth TEXT,
    notes TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS batches (
    id INTEGER PRIMARY KEY,
    medicine_id INTEGER NOT NULL REFERENCES medicines(id),
    batch_number TEXT NOT NULL,
    expiry_date TEXT NOT NULL,
    quantity INTEGER NOT NULL DEFAULT 0 CHECK (quantity >= 0),
    unit_cost INTEGER NOT NULL CHECK (unit_cost >= 0),
    received_at TEXT NOT NULL,
    UNIQUE (medicine_id, batch_number)
);
CREATE TABLE IF NOT EXISTS grns (
    id INTEGER PRIMARY KEY,
    grn_number TEXT NOT NULL UNIQUE,
    supplier_id INTEGER NOT NULL REFERENCES suppliers(id),
    invoice_reference TEXT NOT NULL,
    medicine_id INTEGER NOT NULL REFERENCES medicines(id),
    batch_id INTEGER NOT NULL REFERENCES batches(id),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_cost INTEGER NOT NULL CHECK (unit_cost >= 0),
    notes TEXT NOT NULL DEFAULT '',
    received_by INTEGER NOT NULL REFERENCES users(id),
    received_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sales (
    id INTEGER PRIMARY KEY,
    receipt_number TEXT NOT NULL UNIQUE,
    patient_id INTEGER REFERENCES patients(id),
    prescription_reference TEXT NOT NULL DEFAULT '',
    diagnosis TEXT NOT NULL DEFAULT '',
    prescriber_name TEXT NOT NULL DEFAULT '',
    payment_method TEXT NOT NULL,
    subtotal INTEGER NOT NULL CHECK (subtotal >= 0),
    discount INTEGER NOT NULL CHECK (discount >= 0),
    total INTEGER NOT NULL CHECK (total >= 0),
    notes TEXT NOT NULL DEFAULT '',
    sold_by INTEGER NOT NULL REFERENCES users(id),
    sold_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sale_lines (
    id INTEGER PRIMARY KEY,
    sale_id INTEGER NOT NULL REFERENCES sales(id),
    medicine_id INTEGER NOT NULL REFERENCES medicines(id),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_price INTEGER NOT NULL CHECK (unit_price >= 0),
    line_total INTEGER NOT NULL CHECK (line_total >= 0),
    instructions TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS sale_allocations (
    id INTEGER PRIMARY KEY,
    sale_line_id INTEGER NOT NULL REFERENCES sale_lines(id),
    batch_id INTEGER NOT NULL REFERENCES batches(id),
    quantity INTEGER NOT NULL CHECK (quantity > 0)
);
CREATE TABLE IF NOT EXISTS stock_adjustments (
    id INTEGER PRIMARY KEY,
    adjustment_number TEXT NOT NULL UNIQUE,
    medicine_id INTEGER NOT NULL REFERENCES medicines(id),
    batch_id INTEGER NOT NULL REFERENCES batches(id),
    adjustment_type TEXT NOT NULL,
    reason TEXT NOT NULL,
    quantity_change INTEGER NOT NULL,
    verified_by TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    adjusted_by INTEGER NOT NULL REFERENCES users(id),
    adjusted_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS stock_movements (
    id INTEGER PRIMARY KEY,
    medicine_id INTEGER NOT NULL REFERENCES medicines(id),
    batch_id INTEGER NOT NULL REFERENCES batches(id),
    movement_type TEXT NOT NULL,
    reference_type TEXT NOT NULL,
    reference_id TEXT NOT NULL,
    quantity_change INTEGER NOT NULL,
    balance_after INTEGER NOT NULL CHECK (balance_after >= 0),
    notes TEXT NOT NULL DEFAULT '',
    moved_by INTEGER NOT NULL REFERENCES users(id),
    moved_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY,
    user_id INTEGER REFERENCES users(id),
    username TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL DEFAULT '',
    entity_id TEXT NOT NULL DEFAULT '',
    details TEXT NOT NULL DEFAULT '',
    occurred_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS staff_messages (
    id INTEGER PRIMARY KEY,
    sender_id INTEGER NOT NULL REFERENCES users(id),
    recipient_id INTEGER NOT NULL REFERENCES users(id),
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    sent_at TEXT NOT NULL,
    read_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_batches_fefo ON batches(medicine_id, expiry_date);
CREATE INDEX IF NOT EXISTS idx_sales_sold_at ON sales(sold_at);
CREATE INDEX IF NOT EXISTS idx_movements_medicine ON stock_movements(medicine_id, moved_at);
CREATE INDEX IF NOT EXISTS idx_audit_occurred ON audit_log(occurred_at);
CREATE INDEX IF NOT EXISTS idx_staff_messages_inbox ON staff_messages(recipient_id, sent_at);
CREATE INDEX IF NOT EXISTS idx_staff_messages_sender ON staff_messages(sender_id, sent_at);
"""


def now_text():
    return datetime.now(UGANDA_TZ).isoformat(timespec="seconds")


def today_text():
    return datetime.now(UGANDA_TZ).date().isoformat()


def date_in_days(days):
    return (datetime.now(UGANDA_TZ).date() + timedelta(days=days)).isoformat()


def make_reference(prefix):
    stamp = datetime.now(UGANDA_TZ).strftime("%Y%m%d")
    return f"{prefix}-{stamp}-{uuid.uuid4().hex[:8].upper()}"


def load_or_create_secret(instance_path):
    configured = os.environ.get("BITMOI_SECRET_KEY")
    if configured:
        if len(configured) < 32:
            raise RuntimeError("BITMOI_SECRET_KEY must contain at least 32 characters.")
        return configured
    os.makedirs(instance_path, exist_ok=True)
    secret_path = os.path.join(instance_path, "secret_key")
    try:
        with open(secret_path, "x", encoding="utf-8") as secret_file:
            secret_file.write(secrets.token_urlsafe(64))
    except FileExistsError:
        pass
    with open(secret_path, "r", encoding="utf-8") as secret_file:
        return secret_file.read().strip()


def connect_database(path):
    connection = sqlite3.connect(path, timeout=15, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 15000")
    return connection


def init_database(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    connection = connect_database(path)
    try:
        connection.executescript(SCHEMA)
        migrate_columns(connection)
        connection.execute("PRAGMA journal_mode = WAL")
        connection.commit()
    finally:
        connection.close()


def migrate_columns(connection):
    migrations = {
        "sales": {
            "diagnosis": "TEXT NOT NULL DEFAULT ''",
            "prescriber_name": "TEXT NOT NULL DEFAULT ''",
        },
        "sale_lines": {
            "instructions": "TEXT NOT NULL DEFAULT ''",
        },
    }
    for table, columns in migrations.items():
        existing = {
            row["name"] for row in connection.execute(f"PRAGMA table_info({table})")
        }
        for column, definition in columns.items():
            if column not in existing:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def create_app(test_config=None):
    configured_instance_path = os.environ.get("BITMOI_INSTANCE_PATH")
    app = Flask(
        __name__,
        instance_path=configured_instance_path,
        instance_relative_config=True,
        static_folder="static",
        static_url_path="/static",
    )
    os.makedirs(app.instance_path, exist_ok=True)
    default_database = os.path.join(app.instance_path, "bitmoi_med.sqlite3")
    supplied_secret = test_config.get("SECRET_KEY") if test_config else None
    app.config.from_mapping(
        SECRET_KEY=supplied_secret or load_or_create_secret(app.instance_path),
        DATABASE=default_database,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SECURE=os.environ.get("BITMOI_COOKIE_SECURE", "1") != "0",
        SESSION_COOKIE_SAMESITE="Strict",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        MAX_CONTENT_LENGTH=1024 * 1024,
        WTF_CSRF_TIME_LIMIT=7200,
    )
    if test_config:
        app.config.update(test_config)
    csrf = CSRFProtect(app)
    del csrf
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    init_database(app.config["DATABASE"])
    dummy_password_hash = generate_password_hash(secrets.token_urlsafe(24), method="scrypt")

    @app.before_request
    def load_current_user():
        g.user = None
        user_id = session.get("user_id")
        if user_id:
            user = get_db().execute(
                "SELECT id, username, full_name, role, active, must_change_password "
                "FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
            if user and user["active"]:
                g.user = user
            else:
                session.clear()
        if g.user and g.user["must_change_password"] and request.endpoint not in {
            "change_password", "logout", "static"
        }:
            return redirect(url_for("change_password"))

    @app.after_request
    def apply_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; "
            "form-action 'self'; base-uri 'self'; frame-ancestors 'none'"
        )
        response.headers["Cache-Control"] = "no-store"
        if request.is_secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    @app.context_processor
    def inject_user_context():
        return {
            "current_user": getattr(g, "user", None),
            "can": has_permission,
            "money": lambda value: f"UGX {int(value or 0):,}",
            "today": today_text(),
        }

    @app.teardown_appcontext
    def close_database(_error=None):
        connection = g.pop("db", None)
        if connection is not None:
            connection.close()

    def requires(permission):
        def decorator(view):
            @wraps(view)
            def wrapped(*args, **kwargs):
                if not g.user:
                    return redirect(url_for("login", next=request.path))
                if not has_permission(permission):
                    abort(403)
                return view(*args, **kwargs)
            return wrapped
        return decorator

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.user:
            return redirect(url_for("index"))
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            attempt_key = hashlib.sha256(
                (request.remote_addr or "unknown").encode("utf-8")
                + b":"
                + username.casefold().encode("utf-8")
            ).hexdigest()
            attempt = get_db().execute(
                "SELECT failures, locked_until FROM login_attempts WHERE attempt_key = ?",
                (attempt_key,),
            ).fetchone()
            current_time = now_text()
            if attempt and attempt["locked_until"] and attempt["locked_until"] > current_time:
                flash("Sign-in temporarily locked after repeated failed attempts. Try again later.", "error")
                return render_template("login.html"), 429
            user = get_db().execute(
                "SELECT * FROM users WHERE username = ? COLLATE NOCASE",
                (username,),
            ).fetchone()
            password_hash = user["password_hash"] if user else dummy_password_hash
            password_matches = check_password_hash(password_hash, password)
            if user and user["active"] and password_matches:
                get_db().execute("DELETE FROM login_attempts WHERE attempt_key = ?", (attempt_key,))
                session.clear()
                session["user_id"] = user["id"]
                session.permanent = True
                write_audit("Sign-in", "user", user["id"], "Successful sign-in", user)
                return redirect(url_for("index"))
            failures = (attempt["failures"] if attempt else 0) + 1
            locked_until = (
                (datetime.now(UGANDA_TZ) + timedelta(minutes=15)).isoformat(timespec="seconds")
                if failures >= 5 else None
            )
            get_db().execute(
                "INSERT INTO login_attempts (attempt_key, failures, locked_until, updated_at) "
                "VALUES (?, ?, ?, ?) ON CONFLICT(attempt_key) DO UPDATE SET "
                "failures = excluded.failures, locked_until = excluded.locked_until, "
                "updated_at = excluded.updated_at",
                (attempt_key, failures, locked_until, current_time),
            )
            write_audit(
                "Sign-in failed", "security", attempt_key[:12],
                "Invalid credentials or inactive account",
                user if user else None,
            )
            flash("Invalid username or password.", "error")
        return render_template("login.html")

    @app.post("/logout")
    def logout():
        if g.user:
            write_audit("Sign-out", "user", g.user["id"], "User signed out")
        session.clear()
        flash("You have been signed out.", "success")
        return redirect(url_for("login"))

    @app.route("/account/password", methods=["GET", "POST"])
    def change_password():
        if not g.user:
            return redirect(url_for("login"))
        if request.method == "POST":
            old_password = request.form.get("old_password", "")
            new_password = request.form.get("new_password", "")
            confirmation = request.form.get("confirm_password", "")
            user = get_db().execute(
                "SELECT password_hash FROM users WHERE id = ?", (g.user["id"],)
            ).fetchone()
            if not check_password_hash(user["password_hash"], old_password):
                flash("Current password was not correct.", "error")
            elif len(new_password) < 12:
                flash("Use a new password with at least 12 characters.", "error")
            elif new_password != confirmation:
                flash("New password and confirmation do not match.", "error")
            else:
                get_db().execute(
                    "UPDATE users SET password_hash = ?, must_change_password = 0, updated_at = ? WHERE id = ?",
                    (generate_password_hash(new_password, method="scrypt"), now_text(), g.user["id"]),
                )
                write_audit("Password changed", "user", g.user["id"], "User changed password")
                flash("Password updated.", "success")
                return redirect(url_for("index"))
        return render_template("password.html")

    @app.get("/")
    @requires("dashboard.read")
    def index():
        connection = get_db()
        metrics = {
            "stock": stock_total(connection),
            "medicines": connection.execute(
                "SELECT COUNT(*) FROM medicines WHERE active = 1"
            ).fetchone()[0],
            "low_stock": connection.execute(
                "SELECT COUNT(*) FROM (SELECT m.id FROM medicines m LEFT JOIN batches b "
                "ON b.medicine_id = m.id AND b.expiry_date >= ? WHERE m.active = 1 "
                "GROUP BY m.id HAVING COALESCE(SUM(b.quantity), 0) <= m.reorder_level)",
                (today_text(),),
            ).fetchone()[0],
            "today_sales": connection.execute(
                "SELECT COALESCE(SUM(total), 0) FROM sales WHERE substr(sold_at, 1, 10) = ?",
                (today_text(),),
            ).fetchone()[0],
            "today_transactions": connection.execute(
                "SELECT COUNT(*) FROM sales WHERE substr(sold_at, 1, 10) = ?",
                (today_text(),),
            ).fetchone()[0],
            "inventory_value": connection.execute(
                "SELECT COALESCE(SUM(b.quantity * b.unit_cost), 0) FROM batches b "
                "WHERE b.expiry_date >= ?",
                (today_text(),),
            ).fetchone()[0],
        }
        attention = [item for item in inventory_records(connection) if item["active"]]
        recent_sales = connection.execute(
            "SELECT s.*, p.full_name AS patient_name, u.full_name AS cashier FROM sales s "
            "LEFT JOIN patients p ON p.id = s.patient_id "
            "JOIN users u ON u.id = s.sold_by ORDER BY s.id DESC LIMIT 6"
        ).fetchall()
        expiring = connection.execute(
            "SELECT m.name, b.batch_number, b.expiry_date, b.quantity FROM batches b "
            "JOIN medicines m ON m.id = b.medicine_id WHERE b.quantity > 0 "
            "AND b.expiry_date BETWEEN ? AND ? ORDER BY b.expiry_date LIMIT 6",
            (today_text(), date_in_days(90)),
        ).fetchall()
        return render_template(
            "workspace.html",
            page="overview",
            title="Overview",
            metrics=metrics,
            low_stock=[item for item in attention if item["stock_on_hand"] <= item["reorder_level"]][:5],
            recent_sales=recent_sales,
            expiring=expiring,
        )

    @app.get("/inventory")
    @requires("inventory.read")
    def inventory():
        connection = get_db()
        records = inventory_records(connection, request.args.get("q", "").strip())
        batch_rows = connection.execute(
            "SELECT b.*, m.sku, m.name AS medicine_name FROM batches b "
            "JOIN medicines m ON m.id = b.medicine_id ORDER BY m.name, b.expiry_date"
        ).fetchall()
        batches = {}
        for batch in batch_rows:
            batches.setdefault(batch["medicine_id"], []).append(batch)
        return render_template(
            "workspace.html", page="inventory", title="Inventory",
            medicines=records, batches=batches, search=request.args.get("q", ""),
            inventory_value=(
                connection.execute(
                    "SELECT COALESCE(SUM(quantity * unit_cost), 0) FROM batches WHERE expiry_date >= ?",
                    (today_text(),),
                ).fetchone()[0]
                if has_permission("procurement.read") else None
            ),
        )

    @app.post("/medicines/save")
    @requires("inventory.write")
    def save_medicine():
        form = request.form
        name = form.get("name", "").strip()
        sku = form.get("sku", "").strip()
        strength = form.get("form_strength", "").strip()
        category = form.get("category", "").strip()
        if not all((name, sku, strength, category)):
            flash("Name, SKU, form/strength and category are required.", "error")
            return redirect(url_for("inventory"))
        try:
            reorder = parse_nonnegative_int(form.get("reorder_level"), "Reorder level")
            price = parse_nonnegative_int(form.get("unit_price"), "Selling price")
        except ValueError as error:
            flash(str(error), "error")
            return redirect(url_for("inventory"))
        controlled = 1 if form.get("controlled") == "1" else 0
        active = 1 if form.get("active", "1") == "1" else 0
        timestamp = now_text()
        medicine_id = form.get("id", "").strip()
        try:
            if medicine_id:
                cursor = get_db().execute(
                    "UPDATE medicines SET sku = ?, name = ?, form_strength = ?, category = ?, "
                    "reorder_level = ?, unit_price = ?, controlled = ?, active = ?, updated_at = ? WHERE id = ?",
                    (sku, name, strength, category, reorder, price, controlled, active, timestamp, medicine_id),
                )
                if not cursor.rowcount:
                    abort(404)
                action = "Medicine updated"
            else:
                cursor = get_db().execute(
                    "INSERT INTO medicines (sku, name, form_strength, category, reorder_level, "
                    "unit_price, controlled, active, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (sku, name, strength, category, reorder, price, controlled, active, timestamp, timestamp),
                )
                medicine_id = cursor.lastrowid
                action = "Medicine created"
            write_audit(action, "medicine", medicine_id, f"{sku} · {name}")
            flash("Medicine information saved.", "success")
        except sqlite3.IntegrityError:
            flash("That SKU is already in use.", "error")
        return redirect(url_for("inventory"))

    @app.get("/procurement")
    @requires("procurement.read")
    def procurement():
        connection = get_db()
        suppliers = connection.execute(
            "SELECT * FROM suppliers ORDER BY active DESC, name"
        ).fetchall()
        medicines = connection.execute(
            "SELECT m.*, COALESCE(SUM(CASE WHEN b.expiry_date >= ? THEN b.quantity ELSE 0 END), 0) AS stock_on_hand "
            "FROM medicines m LEFT JOIN batches b ON b.medicine_id = m.id "
            "WHERE m.active = 1 GROUP BY m.id ORDER BY m.name",
            (today_text(),),
        ).fetchall()
        grns = connection.execute(
            "SELECT g.*, s.name AS supplier_name, m.name AS medicine_name, b.batch_number, "
            "b.expiry_date, u.full_name AS receiver FROM grns g JOIN suppliers s ON s.id = g.supplier_id "
            "JOIN medicines m ON m.id = g.medicine_id JOIN batches b ON b.id = g.batch_id "
            "JOIN users u ON u.id = g.received_by ORDER BY g.id DESC LIMIT 100"
        ).fetchall()
        return render_template(
            "workspace.html", page="procurement", title="Procurement & GRNs",
            suppliers=suppliers, medicines=medicines, grns=grns,
        )

    @app.post("/suppliers/save")
    @requires("procurement.write")
    def save_supplier():
        name = request.form.get("name", "").strip()
        contact = request.form.get("contact", "").strip()
        supplier_id = request.form.get("id", "").strip()
        if not name:
            flash("Supplier name is required.", "error")
            return redirect(url_for("procurement"))
        try:
            if supplier_id:
                cursor = get_db().execute(
                    "UPDATE suppliers SET name = ?, contact = ?, active = ?, updated_at = ? WHERE id = ?",
                    (name, contact, 1 if request.form.get("active", "1") == "1" else 0, now_text(), supplier_id),
                )
                if not cursor.rowcount:
                    abort(404)
                action = "Supplier updated"
            else:
                cursor = get_db().execute(
                    "INSERT INTO suppliers (name, contact, updated_at) VALUES (?, ?, ?)",
                    (name, contact, now_text()),
                )
                supplier_id = cursor.lastrowid
                action = "Supplier created"
            write_audit(action, "supplier", supplier_id, name)
            flash("Supplier information saved.", "success")
        except sqlite3.IntegrityError:
            flash("A supplier with that name already exists.", "error")
        return redirect(url_for("procurement"))

    @app.post("/grns/receive")
    @requires("procurement.write")
    def receive_goods():
        form = request.form
        supplier_id = form.get("supplier_id", "").strip()
        medicine_id = form.get("medicine_id", "").strip()
        batch_number = form.get("batch_number", "").strip()
        expiry_date = form.get("expiry_date", "").strip()
        invoice_reference = form.get("invoice_reference", "").strip()
        try:
            quantity = parse_positive_int(form.get("quantity"), "Quantity received")
            unit_cost = parse_nonnegative_int(form.get("unit_cost"), "Unit cost")
            date.fromisoformat(expiry_date)
        except (ValueError, TypeError) as error:
            flash(str(error) or "Enter a valid expiry date.", "error")
            return redirect(url_for("procurement"))
        if expiry_date < today_text():
            flash("Expired stock cannot be received.", "error")
            return redirect(url_for("procurement"))
        if not all((supplier_id, medicine_id, batch_number, invoice_reference)):
            flash("Supplier, item, batch and delivery reference are required.", "error")
            return redirect(url_for("procurement"))
        connection = get_db()
        supplier = connection.execute(
            "SELECT id FROM suppliers WHERE id = ? AND active = 1", (supplier_id,)
        ).fetchone()
        medicine = connection.execute(
            "SELECT id, name FROM medicines WHERE id = ? AND active = 1", (medicine_id,)
        ).fetchone()
        if not supplier or not medicine:
            flash("Choose an active supplier and medicine.", "error")
            return redirect(url_for("procurement"))
        grn_number = make_reference("GRN")
        timestamp = now_text()
        try:
            connection.execute("BEGIN IMMEDIATE")
            batch = connection.execute(
                "SELECT id, expiry_date, unit_cost FROM batches WHERE medicine_id = ? AND batch_number = ?",
                (medicine_id, batch_number),
            ).fetchone()
            if batch:
                if batch["expiry_date"] != expiry_date or batch["unit_cost"] != unit_cost:
                    raise ValueError("This batch already exists with a different expiry date or unit cost.")
                batch_id = batch["id"]
                connection.execute(
                    "UPDATE batches SET quantity = quantity + ? WHERE id = ?",
                    (quantity, batch_id),
                )
            else:
                cursor = connection.execute(
                    "INSERT INTO batches (medicine_id, batch_number, expiry_date, quantity, unit_cost, received_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (medicine_id, batch_number, expiry_date, quantity, unit_cost, timestamp),
                )
                batch_id = cursor.lastrowid
            connection.execute(
                "INSERT INTO grns (grn_number, supplier_id, invoice_reference, medicine_id, batch_id, "
                "quantity, unit_cost, notes, received_by, received_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (grn_number, supplier_id, invoice_reference, medicine_id, batch_id, quantity,
                 unit_cost, form.get("notes", "").strip(), g.user["id"], timestamp),
            )
            balance = stock_on_hand(medicine_id, connection)
            connection.execute(
                "INSERT INTO stock_movements (medicine_id, batch_id, movement_type, reference_type, "
                "reference_id, quantity_change, balance_after, notes, moved_by, moved_at) "
                "VALUES (?, ?, 'Goods received', 'GRN', ?, ?, ?, ?, ?, ?)",
                (medicine_id, batch_id, grn_number, quantity, balance, invoice_reference, g.user["id"], timestamp),
            )
            connection.commit()
            write_audit("Goods received", "GRN", grn_number, f"{medicine['name']} · batch {batch_number} · +{quantity}")
            flash(f"GRN {grn_number} posted. Stock balance at hand: {balance}.", "success")
        except ValueError as error:
            connection.rollback()
            flash(str(error), "error")
        except sqlite3.IntegrityError:
            connection.rollback()
            flash("That batch number already exists with conflicting details.", "error")
        except Exception:
            connection.rollback()
            raise
        return redirect(url_for("procurement"))

    @app.get("/patients")
    @requires("patients.read")
    def patients():
        connection = get_db()
        records = connection.execute(
            "SELECT p.*, (SELECT COUNT(*) FROM sales s WHERE s.patient_id = p.id) AS sale_count "
            "FROM patients p ORDER BY p.active DESC, p.full_name"
        ).fetchall()
        history_rows = connection.execute(
            "SELECT s.patient_id, s.receipt_number, s.sold_at, s.prescription_reference, s.diagnosis, "
            "sl.quantity, sl.unit_price, m.name AS medicine_name "
            "FROM sales s JOIN sale_lines sl ON sl.sale_id = s.id "
            "JOIN medicines m ON m.id = sl.medicine_id WHERE s.patient_id IS NOT NULL "
            "ORDER BY s.id DESC"
        ).fetchall()
        history = {}
        for row in history_rows:
            history.setdefault(row["patient_id"], []).append(row)
        return render_template(
            "workspace.html", page="patients", title="Patient records",
            patients=records, medication_history=history,
        )

    @app.post("/patients/save")
    @requires("patients.write")
    def save_patient():
        form = request.form
        name = form.get("full_name", "").strip()
        record_number = form.get("record_number", "").strip()
        phone = form.get("phone", "").strip()
        dob = form.get("date_of_birth", "").strip()
        notes = form.get("notes", "").strip()
        patient_id = form.get("id", "").strip()
        if not name or not record_number:
            flash("Patient name and record number are required.", "error")
            return redirect(url_for("patients"))
        if dob:
            try:
                date.fromisoformat(dob)
            except ValueError:
                flash("Enter a valid date of birth.", "error")
                return redirect(url_for("patients"))
        timestamp = now_text()
        try:
            if patient_id:
                cursor = get_db().execute(
                    "UPDATE patients SET record_number = ?, full_name = ?, phone = ?, date_of_birth = ?, "
                    "notes = ?, active = ?, updated_at = ? WHERE id = ?",
                    (record_number, name, phone, dob or None, notes,
                     1 if form.get("active", "1") == "1" else 0, timestamp, patient_id),
                )
                if not cursor.rowcount:
                    abort(404)
                action = "Patient record updated"
            else:
                cursor = get_db().execute(
                    "INSERT INTO patients (record_number, full_name, phone, date_of_birth, notes, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (record_number, name, phone, dob or None, notes, timestamp, timestamp),
                )
                patient_id = cursor.lastrowid
                action = "Patient record created"
            write_audit(action, "patient", patient_id, f"{record_number} · {name}")
            flash("Patient information saved.", "success")
        except sqlite3.IntegrityError:
            flash("That patient record number is already in use.", "error")
        return redirect(url_for("patients"))

    @app.get("/dispensing")
    @requires("dispensing.read")
    def dispensing():
        patients_list = get_db().execute(
            "SELECT id, record_number, full_name, notes FROM patients WHERE active = 1 ORDER BY full_name"
        ).fetchall()
        medicines = inventory_records(get_db())
        recent_receipt = request.args.get("receipt", "").strip()
        receipt = None
        if recent_receipt:
            receipt = get_sale(recent_receipt)
            if receipt and not has_permission("sales.read"):
                abort(403)
        return render_template(
            "workspace.html", page="dispensing", title="Dispense & bill",
            patients=patients_list, medicines=[item for item in medicines if item["active"]],
            receipt=receipt,
        )

    @app.post("/dispensing/complete")
    @requires("dispensing.write")
    def complete_dispense():
        connection = get_db()
        patient_id = request.form.get("patient_id", "").strip() or None
        prescription = request.form.get("prescription_reference", "").strip()
        diagnosis = request.form.get("diagnosis", "").strip()
        prescriber_name = request.form.get("prescriber_name", "").strip()
        payment = request.form.get("payment_method", "")
        notes = request.form.get("notes", "").strip()
        try:
            discount = parse_nonnegative_int(request.form.get("discount", "0"), "Discount")
            medicine_ids = request.form.getlist("medicine_id")
            quantities = request.form.getlist("quantity")
            instructions = request.form.getlist("instructions")
            if not instructions:
                instructions = [""] * len(medicine_ids)
            if not medicine_ids or len(medicine_ids) != len(quantities):
                raise ValueError("Add at least one medicine and quantity.")
            if len(medicine_ids) != len(instructions):
                raise ValueError("Add dispensing instructions for each medicine line.")
            if payment not in PAYMENT_METHODS:
                raise ValueError("Select a valid payment method.")
            if len(diagnosis) > 500 or len(prescriber_name) > 120 or len(notes) > 1000:
                raise ValueError("Diagnosis, prescriber, or dispensing note exceeds the allowed length.")
            patient = None
            if patient_id:
                patient = connection.execute(
                    "SELECT id, full_name FROM patients WHERE id = ? AND active = 1", (patient_id,)
                ).fetchone()
                if not patient:
                    raise ValueError("Select an active patient or leave the patient blank for a walk-in sale.")
            requested = {}
            dispense_lines = []
            for medicine_id, raw_quantity, instruction in zip(medicine_ids, quantities, instructions):
                if not medicine_id:
                    raise ValueError("Select a medicine for every dispense line.")
                quantity = parse_positive_int(raw_quantity, "Dispensed quantity")
                requested[medicine_id] = requested.get(medicine_id, 0) + quantity
                dispense_lines.append({
                    "medicine_id": medicine_id,
                    "quantity": quantity,
                    "instructions": instruction.strip(),
                })
                if len(instruction) > 1000:
                    raise ValueError("Dispensing instructions must be 1000 characters or fewer.")
            if prescription and any(not line["instructions"] for line in dispense_lines):
                raise ValueError("Enter dispensing instructions for every medicine on the prescription.")
            connection.execute("BEGIN IMMEDIATE")
            selected = {}
            subtotal = 0
            for medicine_id, quantity in requested.items():
                medicine = connection.execute(
                    "SELECT * FROM medicines WHERE id = ? AND active = 1", (medicine_id,)
                ).fetchone()
                if not medicine:
                    raise ValueError("A selected medicine is no longer active.")
                if medicine["controlled"] and (
                    g.user["role"] not in ("Administrator", "Manager", "Pharmacist")
                    or not prescription
                ):
                    raise ValueError("Controlled medicines require an authorized pharmacist and prescription reference.")
                batches = connection.execute(
                    "SELECT * FROM batches WHERE medicine_id = ? AND expiry_date >= ? AND quantity > 0 "
                    "ORDER BY expiry_date, id",
                    (medicine_id, today_text()),
                ).fetchall()
                available = sum(batch["quantity"] for batch in batches)
                if quantity > available:
                    raise ValueError(
                        f"Insufficient stock for {medicine['name']}. Stock balance at hand: {available}."
                    )
                selected[medicine_id] = {
                    "medicine": medicine,
                    "batches": batches,
                    "batch_remaining": {batch["id"]: batch["quantity"] for batch in batches},
                }
                subtotal += medicine["unit_price"] * quantity
            if discount > subtotal:
                raise ValueError("Discount cannot be greater than the sale subtotal.")
            receipt_number = make_reference("RCT")
            timestamp = now_text()
            cursor = connection.execute(
                "INSERT INTO sales (receipt_number, patient_id, prescription_reference, diagnosis, "
                "prescriber_name, payment_method, subtotal, discount, total, notes, sold_by, sold_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (receipt_number, patient_id, prescription, diagnosis, prescriber_name,
                 payment, subtotal, discount, subtotal - discount, notes, g.user["id"], timestamp),
            )
            sale_id = cursor.lastrowid
            for dispense_line in dispense_lines:
                medicine_id = dispense_line["medicine_id"]
                medicine = selected[medicine_id]["medicine"]
                batches = selected[medicine_id]["batches"]
                quantity = dispense_line["quantity"]
                line_total = medicine["unit_price"] * quantity
                line_cursor = connection.execute(
                    "INSERT INTO sale_lines (sale_id, medicine_id, quantity, unit_price, line_total, "
                    "instructions) VALUES (?, ?, ?, ?, ?, ?)",
                    (sale_id, medicine_id, quantity, medicine["unit_price"], line_total,
                     dispense_line["instructions"]),
                )
                remaining = quantity
                for batch in batches:
                    if remaining <= 0:
                        break
                    available_in_batch = selected[medicine_id]["batch_remaining"][batch["id"]]
                    allocated = min(remaining, available_in_batch)
                    if allocated <= 0:
                        continue
                    updated = connection.execute(
                        "UPDATE batches SET quantity = quantity - ? WHERE id = ? AND quantity >= ?",
                        (allocated, batch["id"], allocated),
                    )
                    if updated.rowcount != 1:
                        raise ValueError("Stock changed while dispensing. Reload and retry.")
                    selected[medicine_id]["batch_remaining"][batch["id"]] -= allocated
                    connection.execute(
                        "INSERT INTO sale_allocations (sale_line_id, batch_id, quantity) VALUES (?, ?, ?)",
                        (line_cursor.lastrowid, batch["id"], allocated),
                    )
                    remaining -= allocated
                    balance = stock_on_hand(medicine_id, connection)
                    connection.execute(
                        "INSERT INTO stock_movements (medicine_id, batch_id, movement_type, reference_type, "
                        "reference_id, quantity_change, balance_after, notes, moved_by, moved_at) "
                        "VALUES (?, ?, 'Dispense', 'Sale', ?, ?, ?, ?, ?, ?)",
                        (medicine_id, batch["id"], receipt_number, -allocated, balance, prescription,
                         g.user["id"], timestamp),
                    )
            write_audit(
                "Sale completed", "sale", receipt_number,
                f"{patient['full_name'] if patient else 'Walk-in'} · {len(dispense_lines)} medicine line(s) · UGX {subtotal - discount:,}",
            )
            connection.commit()
            flash("Sale completed. FEFO allocation posted and stock balance updated.", "success")
            return redirect(url_for("dispensing", receipt=receipt_number))
        except ValueError as error:
            connection.rollback()
            flash(str(error), "error")
        except sqlite3.IntegrityError:
            connection.rollback()
            flash("The sale could not be posted because a related record changed. Reload and retry.", "error")
        return redirect(url_for("dispensing"))

    @app.get("/sales")
    @requires("sales.read")
    def sales():
        connection = get_db()
        records = connection.execute(
            "SELECT s.*, p.full_name AS patient_name, u.full_name AS cashier, "
            "(SELECT COUNT(*) FROM sale_lines sl WHERE sl.sale_id = s.id) AS line_count "
            "FROM sales s LEFT JOIN patients p ON p.id = s.patient_id "
            "JOIN users u ON u.id = s.sold_by ORDER BY s.id DESC LIMIT 500"
        ).fetchall()
        return render_template(
            "workspace.html", page="sales", title="Sales & billing",
            sales=records, stock_balance=stock_total(connection),
        )

    @app.get("/sales/<receipt_number>")
    @requires("sales.read")
    def sale_receipt(receipt_number):
        receipt = get_sale(receipt_number)
        if not receipt:
            abort(404)
        write_audit("Receipt opened", "sale", receipt_number)
        return render_template("receipt.html", receipt=receipt)

    @app.get("/sales/<receipt_number>/prescription")
    @requires("sales.read")
    def prescription_form(receipt_number):
        receipt = get_sale(receipt_number)
        if not receipt:
            abort(404)
        write_audit("Dispensing form opened", "sale", receipt_number)
        return render_template("prescription.html", receipt=receipt)

    @app.get("/controlled")
    @requires("controlled.read")
    def controlled_register():
        connection = get_db()
        medicines = inventory_records(connection)
        movements = connection.execute(
            "SELECT sm.*, m.name AS medicine_name, m.sku, b.batch_number, "
            "u.full_name AS staff, s.patient_id, p.full_name AS patient_name, s.prescription_reference, "
            "g.invoice_reference, sp.name AS supplier_name "
            "FROM stock_movements sm JOIN medicines m ON m.id = sm.medicine_id "
            "JOIN batches b ON b.id = sm.batch_id JOIN users u ON u.id = sm.moved_by "
            "LEFT JOIN sales s ON sm.reference_type = 'Sale' AND s.receipt_number = sm.reference_id "
            "LEFT JOIN patients p ON p.id = s.patient_id "
            "LEFT JOIN grns g ON sm.reference_type = 'GRN' AND g.grn_number = sm.reference_id "
            "LEFT JOIN suppliers sp ON sp.id = g.supplier_id "
            "WHERE m.controlled = 1 ORDER BY sm.id DESC LIMIT 500"
        ).fetchall()
        controlled_stock = [medicine for medicine in medicines if medicine["controlled"]]
        return render_template(
            "workspace.html", page="controlled", title="Controlled register",
            medicines=controlled_stock, movements=movements,
        )

    @app.get("/adjustments")
    @requires("adjustments.read")
    def adjustments():
        connection = get_db()
        medicines = inventory_records(connection)
        batches = connection.execute(
            "SELECT b.*, m.name AS medicine_name, m.sku FROM batches b JOIN medicines m "
            "ON m.id = b.medicine_id WHERE m.active = 1 ORDER BY m.name, b.expiry_date"
        ).fetchall()
        entries = connection.execute(
            "SELECT a.*, m.name AS medicine_name, b.batch_number, u.full_name AS staff "
            "FROM stock_adjustments a JOIN medicines m ON m.id = a.medicine_id "
            "JOIN batches b ON b.id = a.batch_id JOIN users u ON u.id = a.adjusted_by "
            "ORDER BY a.id DESC LIMIT 300"
        ).fetchall()
        return render_template(
            "workspace.html", page="adjustments", title="Stock adjustments",
            medicines=medicines, batches=batches, entries=entries,
        )

    @app.post("/adjustments/post")
    @requires("adjustments.write")
    def post_adjustment():
        medicine_id = request.form.get("medicine_id", "").strip()
        batch_id = request.form.get("batch_id", "").strip()
        adjustment_type = request.form.get("adjustment_type", "")
        reason = request.form.get("reason", "").strip()
        verified_by = request.form.get("verified_by", "").strip()
        notes = request.form.get("notes", "").strip()
        try:
            quantity = parse_positive_int(request.form.get("quantity"), "Adjustment quantity")
        except ValueError as error:
            flash(str(error), "error")
            return redirect(url_for("adjustments"))
        if adjustment_type not in ADJUSTMENT_TYPES or not reason:
            flash("Select a valid adjustment type and provide a reason.", "error")
            return redirect(url_for("adjustments"))
        direction = ADJUSTMENT_TYPES[adjustment_type]
        connection = get_db()
        timestamp = now_text()
        adjustment_number = make_reference("ADJ")
        try:
            connection.execute("BEGIN IMMEDIATE")
            batch = connection.execute(
                "SELECT b.*, m.name FROM batches b JOIN medicines m ON m.id = b.medicine_id "
                "WHERE b.id = ? AND b.medicine_id = ?",
                (batch_id, medicine_id),
            ).fetchone()
            if not batch:
                raise ValueError("Select a batch belonging to the selected medicine.")
            change = quantity * direction
            if batch["quantity"] + change < 0:
                raise ValueError(f"Adjustment exceeds this batch balance ({batch['quantity']}).")
            connection.execute(
                "UPDATE batches SET quantity = quantity + ? WHERE id = ?",
                (change, batch_id),
            )
            connection.execute(
                "INSERT INTO stock_adjustments (adjustment_number, medicine_id, batch_id, adjustment_type, "
                "reason, quantity_change, verified_by, notes, adjusted_by, adjusted_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (adjustment_number, medicine_id, batch_id, adjustment_type, reason,
                 change, verified_by, notes, g.user["id"], timestamp),
            )
            balance = stock_on_hand(medicine_id, connection)
            connection.execute(
                "INSERT INTO stock_movements (medicine_id, batch_id, movement_type, reference_type, "
                "reference_id, quantity_change, balance_after, notes, moved_by, moved_at) "
                "VALUES (?, ?, ?, 'Adjustment', ?, ?, ?, ?, ?, ?)",
                (medicine_id, batch_id, adjustment_type, adjustment_number, change, balance,
                 reason, g.user["id"], timestamp),
            )
            connection.commit()
            write_audit(
                "Stock adjustment posted", "adjustment", adjustment_number,
                f"{batch['name']} · {adjustment_type} · {change:+d} · {reason}",
            )
            flash(f"Adjustment posted. Stock balance at hand: {balance}.", "success")
        except ValueError as error:
            connection.rollback()
            flash(str(error), "error")
        except Exception:
            connection.rollback()
            raise
        return redirect(url_for("adjustments"))

    @app.get("/messages")
    @requires("messages.read")
    def messages():
        connection = get_db()
        inbox = connection.execute(
            "SELECT sm.*, sender.full_name AS sender_name "
            "FROM staff_messages sm JOIN users sender ON sender.id = sm.sender_id "
            "WHERE sm.recipient_id = ? ORDER BY sm.id DESC LIMIT 100",
            (g.user["id"],),
        ).fetchall()
        sent = connection.execute(
            "SELECT sm.*, recipient.full_name AS recipient_name "
            "FROM staff_messages sm JOIN users recipient ON recipient.id = sm.recipient_id "
            "WHERE sm.sender_id = ? ORDER BY sm.id DESC LIMIT 100",
            (g.user["id"],),
        ).fetchall()
        staff = connection.execute(
            "SELECT id, full_name, role FROM users WHERE active = 1 AND id != ? ORDER BY full_name",
            (g.user["id"],),
        ).fetchall()
        return render_template(
            "workspace.html", page="messages", title="Staff messages",
            inbox=inbox, sent=sent, staff=staff,
        )

    @app.post("/messages/send")
    @requires("messages.write")
    def send_message():
        subject = request.form.get("subject", "").strip()
        body = request.form.get("body", "").strip()
        try:
            recipient_id = parse_positive_int(request.form.get("recipient_id"), "Recipient")
        except ValueError as error:
            flash(str(error), "error")
            return redirect(url_for("messages"))
        if not subject or not body:
            flash("A subject and message are required.", "error")
            return redirect(url_for("messages"))
        if len(subject) > 120 or len(body) > 4000:
            flash("Subject must be 120 characters or fewer and message 4000 characters or fewer.", "error")
            return redirect(url_for("messages"))
        if recipient_id == g.user["id"]:
            flash("Choose another staff member as the recipient.", "error")
            return redirect(url_for("messages"))
        connection = get_db()
        recipient = connection.execute(
            "SELECT id, full_name FROM users WHERE id = ? AND active = 1", (recipient_id,)
        ).fetchone()
        if not recipient:
            flash("Choose an active staff account.", "error")
            return redirect(url_for("messages"))
        try:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                "INSERT INTO staff_messages (sender_id, recipient_id, subject, body, sent_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (g.user["id"], recipient_id, subject, body, now_text()),
            )
            write_audit(
                "Staff message sent", "message", cursor.lastrowid,
                f"To {recipient['full_name']} · {subject}",
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        flash("Message sent to staff.", "success")
        return redirect(url_for("messages"))

    @app.post("/messages/<int:message_id>/read")
    @requires("messages.read")
    def mark_message_read(message_id):
        connection = get_db()
        try:
            connection.execute("BEGIN IMMEDIATE")
            message = connection.execute(
                "SELECT subject FROM staff_messages WHERE id = ? AND recipient_id = ?",
                (message_id, g.user["id"]),
            ).fetchone()
            if not message:
                connection.rollback()
                abort(404)
            updated = connection.execute(
                "UPDATE staff_messages SET read_at = ? "
                "WHERE id = ? AND recipient_id = ? AND read_at IS NULL",
                (now_text(), message_id, g.user["id"]),
            )
            if updated.rowcount:
                write_audit("Staff message read", "message", message_id, message["subject"])
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        return redirect(url_for("messages"))

    @app.get("/reports")
    @requires("reports.read")
    def reports():
        connection = get_db()
        records = [item for item in inventory_records(connection) if item["active"]]
        low_stock = [item for item in records if item["stock_on_hand"] <= item["reorder_level"]]
        expiry_rows = connection.execute(
            "SELECT m.sku, m.name, b.batch_number, b.expiry_date, b.quantity FROM batches b "
            "JOIN medicines m ON m.id = b.medicine_id WHERE b.quantity > 0 AND b.expiry_date BETWEEN ? AND ? "
            "ORDER BY b.expiry_date",
            (today_text(), date_in_days(90)),
        ).fetchall()
        category_stock = connection.execute(
            "SELECT m.category, COUNT(DISTINCT m.id) AS item_lines, "
            "COALESCE(SUM(CASE WHEN b.expiry_date >= ? THEN b.quantity ELSE 0 END), 0) AS stock_on_hand "
            "FROM medicines m LEFT JOIN batches b ON b.medicine_id = m.id "
            "WHERE m.active = 1 GROUP BY m.category ORDER BY stock_on_hand DESC",
            (today_text(),),
        ).fetchall()
        daily_sales = connection.execute(
            "SELECT substr(sold_at, 1, 10) AS sale_day, COUNT(*) AS transactions, "
            "COALESCE(SUM(total), 0) AS amount FROM sales WHERE sold_at >= ? "
            "GROUP BY substr(sold_at, 1, 10) ORDER BY sale_day DESC LIMIT 14",
            (date_in_days(-30),),
        ).fetchall()
        totals = connection.execute(
            "SELECT COUNT(*) AS sale_count, COALESCE(SUM(total), 0) AS sales_total "
            "FROM sales"
        ).fetchone()
        return render_template(
            "workspace.html", page="reports", title="Reports & analytics",
            medicines=records, low_stock=low_stock, expiry_rows=expiry_rows,
            total_sales=totals["sales_total"], sale_count=totals["sale_count"],
            stock_value=(
                connection.execute(
                    "SELECT COALESCE(SUM(quantity * unit_cost), 0) FROM batches WHERE expiry_date >= ?",
                    (today_text(),),
                ).fetchone()[0]
                if has_permission("procurement.read") else None
            ),
            category_stock=category_stock,
            daily_sales=daily_sales,
        )

    @app.get("/users")
    @requires("users.read")
    def users():
        user_rows = get_db().execute(
            "SELECT id, username, full_name, role, active, must_change_password, created_at "
            "FROM users ORDER BY full_name"
        ).fetchall()
        audit_rows = get_db().execute(
            "SELECT * FROM audit_log ORDER BY id DESC LIMIT 200"
        ).fetchall()
        return render_template(
            "workspace.html", page="users", title="Users & audit",
            users=user_rows, audit_rows=audit_rows, roles=ROLES,
        )

    @app.post("/users/save")
    @requires("users.write")
    def save_user():
        form = request.form
        username = form.get("username", "").strip()
        full_name = form.get("full_name", "").strip()
        role = form.get("role", "")
        password = form.get("temporary_password", "")
        user_id = form.get("id", "").strip()
        active = 1 if form.get("active", "1") == "1" else 0
        if not username or not full_name or role not in ROLES:
            flash("Username, full name and a valid role are required.", "error")
            return redirect(url_for("users"))
        if not user_id and len(password) < 12:
            flash("New accounts require a temporary password of at least 12 characters.", "error")
            return redirect(url_for("users"))
        if password and len(password) < 12:
            flash("A password reset must be at least 12 characters.", "error")
            return redirect(url_for("users"))
        timestamp = now_text()
        connection = get_db()
        try:
            if user_id:
                target = connection.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
                if not target:
                    abort(404)
                if int(user_id) == g.user["id"] and (not active or role != "Administrator"):
                    flash("You cannot deactivate or remove your own administrator account.", "error")
                    return redirect(url_for("users"))
                if target["role"] == "Administrator" and (
                    not active or role != "Administrator"
                ):
                    active_admins = connection.execute(
                        "SELECT COUNT(*) FROM users WHERE role = 'Administrator' AND active = 1"
                    ).fetchone()[0]
                    if active_admins <= 1:
                        flash("The last active administrator cannot be deactivated or demoted.", "error")
                        return redirect(url_for("users"))
                if password:
                    connection.execute(
                        "UPDATE users SET username = ?, full_name = ?, role = ?, active = ?, "
                        "password_hash = ?, must_change_password = 1, updated_at = ? WHERE id = ?",
                        (username, full_name, role, active,
                         generate_password_hash(password, method="scrypt"), timestamp, user_id),
                    )
                else:
                    connection.execute(
                        "UPDATE users SET username = ?, full_name = ?, role = ?, active = ?, updated_at = ? WHERE id = ?",
                        (username, full_name, role, active, timestamp, user_id),
                    )
                action = "User account updated"
            else:
                cursor = connection.execute(
                    "INSERT INTO users (username, full_name, password_hash, role, active, "
                    "must_change_password, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 1, ?, ?)",
                    (username, full_name, generate_password_hash(password, method="scrypt"),
                     role, active, timestamp, timestamp),
                )
                user_id = cursor.lastrowid
                action = "User account created"
            write_audit(action, "user", user_id, f"{username} · {role}")
            flash("Account information saved. New or reset-password users must change their password at first sign-in.", "success")
        except sqlite3.IntegrityError:
            flash("That username is already in use.", "error")
        return redirect(url_for("users"))

    @app.errorhandler(403)
    def forbidden(_error):
        return render_template("error.html", code=403, message="Your account is not authorized to access this record or action."), 403

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("error.html", code=404, message="The requested record could not be found."), 404

    @app.cli.command("create-admin")
    def create_admin():
        """Create the first administrator from the pharmacy server console."""
        init_database(app.config["DATABASE"])
        connection = connect_database(app.config["DATABASE"])
        if connection.execute(
            "SELECT COUNT(*) FROM users WHERE role = 'Administrator' AND active = 1"
        ).fetchone()[0]:
            connection.close()
            raise click.ClickException("An active administrator already exists.")
        username = input("Administrator username: ").strip()
        full_name = input("Administrator full name: ").strip()
        password = getpass("Password (minimum 12 characters): ")
        confirmation = getpass("Confirm password: ")
        if not username or not full_name:
            connection.close()
            raise click.ClickException("Username and full name are required.")
        if len(password) < 12 or password != confirmation:
            connection.close()
            raise click.ClickException("Passwords must match and contain at least 12 characters.")
        timestamp = now_text()
        try:
            connection.execute(
                "INSERT INTO users (username, full_name, password_hash, role, active, "
                "must_change_password, created_at, updated_at) VALUES (?, ?, ?, 'Administrator', 1, 0, ?, ?)",
                (username, full_name, generate_password_hash(password, method="scrypt"), timestamp, timestamp),
            )
            connection.commit()
        except sqlite3.IntegrityError as error:
            connection.close()
            raise click.ClickException("Could not create administrator; username may already exist.") from error
        connection.close()
        click.echo("Administrator account created. Keep this server private and configure HTTPS before LAN access.")

    @app.cli.command("backup")
    @click.option("--output", type=click.Path(), default=None, help="Destination SQLite backup file.")
    def backup_database(output):
        """Create a consistent SQLite backup using SQLite's online backup API."""
        backup_directory = os.path.join(app.instance_path, "backups")
        os.makedirs(backup_directory, exist_ok=True)
        destination = output or os.path.join(
            backup_directory,
            "bitmoi-med-" + datetime.now(UGANDA_TZ).strftime("%Y%m%d-%H%M%S") + ".sqlite3",
        )
        os.makedirs(os.path.dirname(os.path.abspath(destination)), exist_ok=True)
        source_connection = connect_database(app.config["DATABASE"])
        target_connection = sqlite3.connect(destination)
        try:
            source_connection.backup(target_connection)
        finally:
            target_connection.close()
            source_connection.close()
        click.echo("Database backup created: " + destination)

    return app


def get_db():
    if "db" not in g:
        g.db = connect_database(current_app_config_database())
    return g.db


def current_app_config_database():
    from flask import current_app
    return current_app.config["DATABASE"]


def has_permission(permission):
    from flask import g
    user = getattr(g, "user", None)
    return bool(user and permission in PERMISSIONS.get(user["role"], set()))


def write_audit(action, entity_type="", entity_id="", details="", user=None):
    from flask import g
    connection = get_db()
    actor = user or getattr(g, "user", None)
    connection.execute(
        "INSERT INTO audit_log (user_id, username, action, entity_type, entity_id, details, occurred_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            actor["id"] if actor else None,
            actor["username"] if actor else "",
            action,
            str(entity_type),
            str(entity_id),
            str(details)[:1000],
            now_text(),
        ),
    )


def parse_nonnegative_int(value, label):
    try:
        number = int(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{label} must be a whole number.") from error
    if number < 0:
        raise ValueError(f"{label} cannot be negative.")
    return number


def parse_positive_int(value, label):
    number = parse_nonnegative_int(value, label)
    if number < 1:
        raise ValueError(f"{label} must be at least 1.")
    return number


def stock_on_hand(medicine_id, connection=None):
    if connection is None:
        connection = get_db()
    return connection.execute(
        "SELECT COALESCE(SUM(quantity), 0) FROM batches "
        "WHERE medicine_id = ? AND expiry_date >= ?",
        (medicine_id, today_text()),
    ).fetchone()[0]


def stock_total(connection=None):
    if connection is None:
        connection = get_db()
    return connection.execute(
        "SELECT COALESCE(SUM(quantity), 0) FROM batches WHERE expiry_date >= ?",
        (today_text(),),
    ).fetchone()[0]


def inventory_records(connection=None, search=""):
    if connection is None:
        connection = get_db()
    pattern = f"%{search}%"
    records = connection.execute(
        "SELECT m.*, COALESCE(SUM(CASE WHEN b.expiry_date >= ? THEN b.quantity ELSE 0 END), 0) "
        "AS stock_on_hand, (SELECT COUNT(*) FROM batches bx WHERE bx.medicine_id = m.id "
        "AND bx.expiry_date >= ? AND bx.quantity > 0) AS active_batches, "
        "(SELECT batch_number FROM batches bx WHERE bx.medicine_id = m.id AND bx.expiry_date >= ? "
        "AND bx.quantity > 0 ORDER BY bx.expiry_date, bx.id LIMIT 1) AS fefo_batch, "
        "(SELECT expiry_date FROM batches bx WHERE bx.medicine_id = m.id AND bx.expiry_date >= ? "
        "AND bx.quantity > 0 ORDER BY bx.expiry_date, bx.id LIMIT 1) AS earliest_expiry "
        "FROM medicines m LEFT JOIN batches b ON b.medicine_id = m.id "
        "WHERE (? = '%%' OR m.sku LIKE ? OR m.name LIKE ? OR m.category LIKE ? OR m.form_strength LIKE ?) "
        "GROUP BY m.id ORDER BY m.active DESC, m.name",
        (today_text(), today_text(), today_text(), today_text(), pattern, pattern, pattern, pattern, pattern),
    ).fetchall()
    return records


def get_sale(receipt_number):
    connection = get_db()
    sale = connection.execute(
        "SELECT s.*, p.record_number, p.full_name AS patient_name, "
        "p.date_of_birth AS patient_date_of_birth, u.full_name AS cashier "
        "FROM sales s LEFT JOIN patients p ON p.id = s.patient_id "
        "JOIN users u ON u.id = s.sold_by WHERE s.receipt_number = ?",
        (receipt_number,),
    ).fetchone()
    if not sale:
        return None
    lines = connection.execute(
        "SELECT sl.*, m.sku, m.name, m.form_strength FROM sale_lines sl "
        "JOIN medicines m ON m.id = sl.medicine_id WHERE sl.sale_id = ?",
        (sale["id"],),
    ).fetchall()
    line_details = []
    for line in lines:
        detail = dict(line)
        detail["stock_on_hand"] = stock_on_hand(line["medicine_id"], connection)
        line_details.append(detail)
    return {"sale": sale, "lines": line_details}


