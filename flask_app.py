import csv
import hmac
import html
import json
import math
import os
import secrets
import smtplib
import ssl
import tempfile
import threading
from datetime import datetime
from io import StringIO

from dotenv import load_dotenv
from flask import (
    Flask,
    abort,
    flash,
    g,
    make_response,
    redirect,
    render_template,
    request,
    session,
)
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import text
from werkzeug.security import check_password_hash, generate_password_hash

load_dotenv()

app = Flask(__name__)

_env_secret = os.environ.get("FLASK_SECRET_KEY", "")
if _env_secret and len(_env_secret.encode("utf-8")) >= 32:
    app.secret_key = _env_secret
elif os.environ.get("VERCEL") or os.environ.get("FLASK_ENV") != "production":
    app.secret_key = secrets.token_hex(32)
else:
    raise RuntimeError("Set FLASK_SECRET_KEY to at least 32 bytes in production.")

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "").lower() == "true",
)

default_db = (
    f"sqlite:///{os.path.join(tempfile.gettempdir(), 'tableledger_v4.db')}"
    if os.environ.get("VERCEL")
    else "sqlite:///database.db"
)
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get("DATABASE_URL", default_db)
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
db = SQLAlchemy(app)

VALID_TRANS_TYPES = {"Income", "Expense"}
VALID_STATUSES = {"Paid", "Pending"}
VALID_PAYMENT_METHODS = {"Cash", "Card", "Online"}
VALID_ROLES = {"admin", "manager", "cashier", "waiter", "kitchen", "staff"}
FOOD_COST_CATEGORIES = {
    "Meat & Poultry",
    "Produce & Groceries",
    "Dairy & Dry Goods",
    "Kitchen Wastage",
}


class Company(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    business_type = db.Column(db.String(50), default="restaurant")
    users = db.relationship("User", backref="company", lazy=True)
    expenses = db.relationship("Expense", backref="company", lazy=True)


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password = db.Column(db.String(200), nullable=False)
    role = db.Column(db.String(20), default="admin")
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False)
    expenses = db.relationship("Expense", backref="user", lazy=True)


class Expense(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False)
    trans_type = db.Column(db.String(50), nullable=False)
    amount = db.Column(db.Float, nullable=False)
    category = db.Column(db.String(100), nullable=False)
    status = db.Column(db.String(20), default="Paid", nullable=False)
    note = db.Column(db.String(200), default="", nullable=False)
    date = db.Column(db.String(100), nullable=False)


class MenuItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False)
    name = db.Column(db.String(100), nullable=False)
    category = db.Column(db.String(60), nullable=False)
    price = db.Column(db.Float, nullable=False)
    available = db.Column(db.Boolean, default=True, nullable=False)


class Customer(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False)
    name = db.Column(db.String(100), nullable=False)
    phone = db.Column(db.String(30), nullable=False)
    points = db.Column(db.Integer, default=0, nullable=False)
    total_spent = db.Column(db.Float, default=0.0, nullable=False)
    visits = db.Column(db.Integer, default=0, nullable=False)


class TableOrder(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False)
    table_label = db.Column(db.String(40), nullable=False)
    items_json = db.Column(db.Text, default="[]", nullable=False)
    kitchen_note = db.Column(db.String(200), default="", nullable=False)
    customer_phone = db.Column(db.String(30), default="", nullable=False)
    subtotal = db.Column(db.Float, default=0.0, nullable=False)
    discount_amount = db.Column(db.Float, default=0.0, nullable=False)
    tax_amount = db.Column(db.Float, default=0.0, nullable=False)
    payment_method = db.Column(db.String(20), default="Cash", nullable=False)
    total_amount = db.Column(db.Float, default=0.0, nullable=False)
    status = db.Column(db.String(20), default="In Kitchen", nullable=False)
    created_by = db.Column(db.String(100), default="", nullable=False)
    created_at = db.Column(db.String(100), nullable=False)

    @property
    def items(self) -> list[dict]:
        try:
            return json.loads(self.items_json or "[]")
        except json.JSONDecodeError:
            return []


class InventoryItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False)
    name = db.Column(db.String(100), nullable=False)
    unit = db.Column(db.String(20), default="kg", nullable=False)
    stock_qty = db.Column(db.Float, default=0.0, nullable=False)
    min_qty = db.Column(db.Float, default=5.0, nullable=False)
    unit_cost = db.Column(db.Float, default=0.0, nullable=False)


class ShiftClosing(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False)
    closed_by = db.Column(db.String(100), nullable=False)
    opening_float = db.Column(db.Float, default=0.0, nullable=False)
    expected_cash = db.Column(db.Float, default=0.0, nullable=False)
    actual_cash = db.Column(db.Float, default=0.0, nullable=False)
    variance = db.Column(db.Float, default=0.0, nullable=False)
    note = db.Column(db.String(200), default="", nullable=False)
    closed_at = db.Column(db.String(100), nullable=False)


class AuditLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("company.id"), nullable=False)
    actor_name = db.Column(db.String(100), nullable=False)
    actor_role = db.Column(db.String(20), nullable=False)
    action = db.Column(db.String(80), nullable=False)
    detail = db.Column(db.String(250), default="", nullable=False)
    created_at = db.Column(db.String(100), nullable=False)


def _log_audit(company_id: int, actor: User, action: str, detail: str = "") -> None:
    db.session.add(
        AuditLog(
            company_id=company_id,
            actor_name=actor.name,
            actor_role=actor.role,
            action=action[:80],
            detail=detail[:250],
            created_at=datetime.now().strftime("%d %b %Y, %I:%M %p"),
        )
    )


def _ensure_sqlite_columns() -> None:
    if not str(app.config["SQLALCHEMY_DATABASE_URI"]).startswith("sqlite"):
        return
    exp_cols = {row[1] for row in db.session.execute(text("PRAGMA table_info(expense)")).fetchall()}
    if "status" not in exp_cols:
        db.session.execute(text("ALTER TABLE expense ADD COLUMN status VARCHAR(20) NOT NULL DEFAULT 'Paid'"))
    if "note" not in exp_cols:
        db.session.execute(text("ALTER TABLE expense ADD COLUMN note VARCHAR(200) NOT NULL DEFAULT ''"))

    ord_cols = {row[1] for row in db.session.execute(text("PRAGMA table_info(table_order)")).fetchall()}
    if "subtotal" not in ord_cols:
        db.session.execute(text("ALTER TABLE table_order ADD COLUMN subtotal FLOAT NOT NULL DEFAULT 0.0"))
    if "discount_amount" not in ord_cols:
        db.session.execute(text("ALTER TABLE table_order ADD COLUMN discount_amount FLOAT NOT NULL DEFAULT 0.0"))
    if "tax_amount" not in ord_cols:
        db.session.execute(text("ALTER TABLE table_order ADD COLUMN tax_amount FLOAT NOT NULL DEFAULT 0.0"))
    if "kitchen_note" not in ord_cols:
        db.session.execute(text("ALTER TABLE table_order ADD COLUMN kitchen_note VARCHAR(200) NOT NULL DEFAULT ''"))
    if "customer_phone" not in ord_cols:
        db.session.execute(text("ALTER TABLE table_order ADD COLUMN customer_phone VARCHAR(30) NOT NULL DEFAULT ''"))
    db.session.commit()


def _seed_company_defaults(company_id: int) -> None:
    if MenuItem.query.filter_by(company_id=company_id).first() is None:
        menu = [
            MenuItem(company_id=company_id, name="Chicken Karahi (Full)", category="Karahi & Handi", price=2450),
            MenuItem(company_id=company_id, name="Mutton Makhni Handi", category="Karahi & Handi", price=3200),
            MenuItem(company_id=company_id, name="Special Chicken Biryani", category="Rice & Biryani", price=680),
            MenuItem(company_id=company_id, name="Beef Pulao Platter", category="Rice & Biryani", price=790),
            MenuItem(company_id=company_id, name="Malai Boti Seekh", category="BBQ", price=1150),
            MenuItem(company_id=company_id, name="Beef Seekh Kabab (4 pcs)", category="BBQ", price=980),
            MenuItem(company_id=company_id, name="Roghni Naan", category="Sides & Naan", price=90),
            MenuItem(company_id=company_id, name="Garlic Naan", category="Sides & Naan", price=120),
            MenuItem(company_id=company_id, name="Mint Raita & Salad", category="Sides & Naan", price=180),
            MenuItem(company_id=company_id, name="Fresh Lime Soda", category="Drinks", price=240),
            MenuItem(company_id=company_id, name="Peshawari Kahwa", category="Drinks", price=150),
        ]
        db.session.add_all(menu)

    if InventoryItem.query.filter_by(company_id=company_id).first() is None:
        stock = [
            InventoryItem(company_id=company_id, name="Chicken (Boneless & Curry Cut)", unit="kg", stock_qty=14.0, min_qty=18.0, unit_cost=640),
            InventoryItem(company_id=company_id, name="Mutton Fresh", unit="kg", stock_qty=11.5, min_qty=8.0, unit_cost=1950),
            InventoryItem(company_id=company_id, name="Super Basmati Rice", unit="kg", stock_qty=42.0, min_qty=20.0, unit_cost=340),
            InventoryItem(company_id=company_id, name="Cooking Oil (Tin)", unit="L", stock_qty=9.0, min_qty=12.0, unit_cost=520),
            InventoryItem(company_id=company_id, name="Fresh Cream & Yogurt", unit="kg", stock_qty=16.0, min_qty=8.0, unit_cost=380),
            InventoryItem(company_id=company_id, name="Takeaway Boxes (Large)", unit="pcs", stock_qty=180.0, min_qty=100.0, unit_cost=38),
        ]
        db.session.add_all(stock)
    db.session.commit()


def ensure_demo_company() -> User:
    demo_email = "demo@tableledger.app"
    existing = User.query.filter_by(email=demo_email).first()
    if existing:
        return existing

    company = Company(name="Lahore Kitchen & Grill", business_type="restaurant")
    db.session.add(company)
    db.session.flush()

    admin_user = User(name="Mehtab (Owner)", email=demo_email, password=generate_password_hash(secrets.token_urlsafe(24)), role="admin", company_id=company.id)
    cashier_user = User(name="Bilal (Cashier)", email="cashier@tableledger.app", password=generate_password_hash(secrets.token_urlsafe(24)), role="cashier", company_id=company.id)
    chef_user = User(name="Usman (Head Chef)", email="kitchen@tableledger.app", password=generate_password_hash(secrets.token_urlsafe(24)), role="kitchen", company_id=company.id)
    db.session.add_all([admin_user, cashier_user, chef_user])
    db.session.flush()

    _seed_company_defaults(company.id)

    now_str = datetime.now().strftime("%d %b %Y, %I:%M %p")
    sample_ledger = [
        Expense(user_id=cashier_user.id, company_id=company.id, trans_type="Income", amount=68500, category="Dine-In Sales", status="Paid", note="Cash · Tables 1–6 lunch & dinner", date=now_str),
        Expense(user_id=cashier_user.id, company_id=company.id, trans_type="Income", amount=24300, category="Takeaway & Delivery", status="Paid", note="Online · Foodpanda & direct orders", date=now_str),
        Expense(user_id=cashier_user.id, company_id=company.id, trans_type="Income", amount=14800, category="Dine-In Sales", status="Paid", note="Card · Family hall evening", date=now_str),
        Expense(user_id=admin_user.id, company_id=company.id, trans_type="Expense", amount=18200, category="Meat & Poultry", status="Paid", note="Al-Fajar Poultry — 28kg chicken", date=now_str),
        Expense(user_id=admin_user.id, company_id=company.id, trans_type="Expense", amount=7400, category="Produce & Groceries", status="Pending", note="Sabzi Mandi — fresh produce", date=now_str),
        Expense(user_id=admin_user.id, company_id=company.id, trans_type="Expense", amount=5600, category="Dairy & Dry Goods", status="Pending", note="Madina Dairy — cream & butter", date=now_str),
        Expense(user_id=admin_user.id, company_id=company.id, trans_type="Expense", amount=4800, category="Utilities & Gas", status="Paid", note="Commercial LPG cylinder refill", date=now_str),
        Expense(user_id=cashier_user.id, company_id=company.id, trans_type="Expense", amount=1900, category="Kitchen Wastage", status="Paid", note="End-of-shift prep spoilage", date=now_str),
    ]
    db.session.add_all(sample_ledger)

    sample_customers = [
        Customer(company_id=company.id, name="Hamza Tariq", phone="0300-4412890", points=184, total_spent=18400, visits=5),
        Customer(company_id=company.id, name="Ayesha Siddiqui", phone="0321-8891204", points=92, total_spent=9200, visits=3),
    ]
    db.session.add_all(sample_customers)

    sample_orders = [
        TableOrder(
            company_id=company.id,
            table_label="Table 2",
            items_json=json.dumps([
                {"name": "Chicken Karahi (Full)", "qty": 1, "price": 2450},
                {"name": "Roghni Naan", "qty": 4, "price": 90},
                {"name": "Fresh Lime Soda", "qty": 3, "price": 240},
            ]),
            kitchen_note="Medium spice, extra green chillies on karahi",
            customer_phone="0300-4412890",
            subtotal=3530,
            discount_amount=0,
            tax_amount=0,
            payment_method="Cash",
            total_amount=3530,
            status="In Kitchen",
            created_by=cashier_user.name,
            created_at=now_str,
        ),
        TableOrder(
            company_id=company.id,
            table_label="Table 5",
            items_json=json.dumps([
                {"name": "Mutton Makhni Handi", "qty": 1, "price": 3200},
                {"name": "Malai Boti Seekh", "qty": 2, "price": 1150},
                {"name": "Garlic Naan", "qty": 5, "price": 120},
            ]),
            kitchen_note="No garlic on 2 naans",
            customer_phone="0321-8891204",
            subtotal=6100,
            discount_amount=300,
            tax_amount=0,
            payment_method="Card",
            total_amount=5800,
            status="Ready",
            created_by=cashier_user.name,
            created_at=now_str,
        ),
        TableOrder(
            company_id=company.id,
            table_label="Delivery",
            items_json=json.dumps([
                {"name": "Special Chicken Biryani", "qty": 4, "price": 680},
                {"name": "Mint Raita & Salad", "qty": 2, "price": 180},
            ]),
            kitchen_note="Pack raita separately",
            subtotal=3080,
            discount_amount=0,
            tax_amount=0,
            payment_method="Online",
            total_amount=3080,
            status="Preparing",
            created_by=cashier_user.name,
            created_at=now_str,
        ),
    ]
    db.session.add_all(sample_orders)

    db.session.add(
        ShiftClosing(
            company_id=company.id,
            closed_by=admin_user.name,
            opening_float=15000,
            expected_cash=60500,
            actual_cash=60250,
            variance=-250,
            note="Yesterday night shift — minor change rounding",
            closed_at="Yesterday, 11:45 PM",
        )
    )
    db.session.add_all([
        AuditLog(company_id=company.id, actor_name=cashier_user.name, actor_role="cashier", action="KOT Created", detail="Table 5 · 3 dishes · PKR 300 discount applied", created_at=now_str),
        AuditLog(company_id=company.id, actor_name=admin_user.name, actor_role="admin", action="Shift Closed", detail="Z-Report variance: -PKR 250", created_at="Yesterday, 11:45 PM"),
    ])
    db.session.commit()
    return admin_user


with app.app_context():
    db.create_all()
    _ensure_sqlite_columns()


SMTP_SERVER = os.environ.get("SMTP_SERVER", "smtp.gmail.com")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))


def send_login_alert(user_name: str, user_email: str) -> None:
    sender_email = os.environ.get("SMTP_SENDER_EMAIL")
    sender_password = os.environ.get("SMTP_SENDER_PASSWORD")
    if not sender_email or not sender_password:
        return
    try:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = "Security Alert: New Login"
        msg["From"] = sender_email
        msg["To"] = user_email
        msg.attach(MIMEText(f"<h3>Hello {html.escape(user_name)},</h3><p>New login detected on TableLedger.</p>", "html"))
        with smtplib.SMTP(SMTP_SERVER, SMTP_PORT, timeout=10) as server:
            server.starttls(context=ssl.create_default_context())
            server.login(sender_email, sender_password)
            server.send_message(msg)
    except (OSError, smtplib.SMTPException):
        app.logger.exception("Login alert email failed.")


def _sanitize_csv_cell(value) -> str:
    text_val = str(value)
    if text_val and text_val[0] in ("=", "+", "-", "@", "\t", "\r"):
        return f"'{text_val}"
    return text_val


def _parse_positive_float(raw_value: str) -> float | None:
    try:
        val = float(raw_value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(val) or val <= 0:
        return None
    return round(val, 2)


def _parse_non_negative_float(raw_value: str) -> float:
    try:
        val = float(raw_value)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(val) or val < 0:
        return 0.0
    return round(val, 2)


def _require_roles(*allowed_roles: str) -> None:
    if g.current_user is None:
        abort(401)
    if g.current_user.role not in allowed_roles:
        abort(403)


def _nav_badges(company_id: int) -> dict:
    pending_count = Expense.query.filter_by(company_id=company_id, trans_type="Expense", status="Pending").count()
    open_tables = TableOrder.query.filter(
        TableOrder.company_id == company_id,
        TableOrder.status.in_(["Open", "In Kitchen", "Preparing", "Ready"]),
    ).count()
    kds_active = TableOrder.query.filter(
        TableOrder.company_id == company_id,
        TableOrder.status.in_(["Open", "In Kitchen", "Preparing"]),
    ).count()
    low_stock_count = InventoryItem.query.filter(
        InventoryItem.company_id == company_id,
        InventoryItem.stock_qty <= InventoryItem.min_qty,
    ).count()
    return {
        "pending_badge": pending_count,
        "open_tables_badge": open_tables,
        "kds_badge": kds_active,
        "low_stock_badge": low_stock_count,
    }


@app.before_request
def load_current_user_and_check_csrf():
    user_id = session.get("user_id")
    g.current_user = None
    if user_id is not None:
        if not isinstance(user_id, int) or isinstance(user_id, bool):
            session.clear()
        else:
            g.current_user = db.session.get(User, user_id)
            if g.current_user is None:
                session.clear()
            elif (
                MenuItem.query.filter_by(company_id=g.current_user.company_id).first() is None
                and TableOrder.query.filter_by(company_id=g.current_user.company_id).first() is None
            ):
                _seed_company_defaults(g.current_user.company_id)

    csrf_token = session.get("_csrf_token")
    if not csrf_token:
        csrf_token = secrets.token_urlsafe(32)
        session["_csrf_token"] = csrf_token

    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        submitted_token = (
            request.form.get("_csrf_token")
            or request.headers.get("X-CSRF-Token", "")
        )
        if not hmac.compare_digest(submitted_token.encode("utf-8"), csrf_token.encode("utf-8")):
            abort(400)


@app.context_processor
def inject_template_context():
    ctx = {
        "current_user": g.current_user,
        "csrf_token": session.get("_csrf_token", ""),
    }
    if g.current_user is not None:
        ctx.update(_nav_badges(g.current_user.company_id))
        ctx["company_name"] = g.current_user.company.name if g.current_user.company else "Restaurant"
    return ctx


@app.route("/health")
def health():
    return {"status": "ok"}


@app.route("/")
def home():
    if g.current_user is None:
        return redirect("/login")
    if g.current_user.role == "kitchen":
        return redirect("/kds")
    if g.current_user.role == "waiter":
        return redirect("/pos")

    company_id = g.current_user.company_id
    all_entries = Expense.query.filter_by(company_id=company_id).order_by(Expense.id.desc()).all()

    total_income = sum(t.amount for t in all_entries if t.trans_type == "Income")
    total_expense = sum(t.amount for t in all_entries if t.trans_type == "Expense")
    balance = total_income - total_expense

    food_cost = sum(t.amount for t in all_entries if t.trans_type == "Expense" and t.category in FOOD_COST_CATEGORIES)
    food_cost_pct = round((food_cost / total_income) * 100, 1) if total_income > 0 else 0.0

    pending_entries = [t for t in all_entries if t.trans_type == "Expense" and t.status == "Pending"]
    pending_total = sum(t.amount for t in pending_entries)

    category_totals: dict[str, float] = {}
    for t in all_entries:
        if t.trans_type == "Expense":
            category_totals[t.category] = category_totals.get(t.category, 0.0) + t.amount

    # Top-selling dishes analytics from active & settled POS orders
    dish_sales: dict[str, dict] = {}
    all_orders = TableOrder.query.filter(
        TableOrder.company_id == company_id,
        TableOrder.status != "Voided",
    ).all()
    for order in all_orders:
        for line in order.items:
            d_name = line.get("name", "")
            qty = int(line.get("qty", 0))
            rev = qty * float(line.get("price", 0))
            if d_name:
                if d_name not in dish_sales:
                    dish_sales[d_name] = {"name": d_name, "qty": 0, "revenue": 0.0}
                dish_sales[d_name]["qty"] += qty
                dish_sales[d_name]["revenue"] += rev
    top_dishes = sorted(dish_sales.values(), key=lambda x: x["qty"], reverse=True)[:5]

    open_orders = [o for o in all_orders if o.status in ("Open", "In Kitchen", "Preparing", "Ready")]
    open_orders_value = sum(o.total_amount for o in open_orders)
    low_stock_items = InventoryItem.query.filter(
        InventoryItem.company_id == company_id,
        InventoryItem.stock_qty <= InventoryItem.min_qty,
    ).all()

    filter_type = request.args.get("filter", "all")
    search_query = request.args.get("q", "").strip().lower()

    visible_entries = all_entries
    if filter_type == "sales":
        visible_entries = [t for t in visible_entries if t.trans_type == "Income"]
    elif filter_type == "expenses":
        visible_entries = [t for t in visible_entries if t.trans_type == "Expense"]
    elif filter_type == "pending":
        visible_entries = pending_entries

    if search_query:
        visible_entries = [
            t for t in visible_entries
            if search_query in t.category.lower() or search_query in (t.note or "").lower()
        ]

    return render_template(
        "restaurant_dashboard.html",
        active_nav="overview",
        transactions=visible_entries,
        total_count=len(all_entries),
        balance=balance,
        income=total_income,
        expense=total_expense,
        food_cost_pct=food_cost_pct,
        pending_total=pending_total,
        pending_count=len(pending_entries),
        open_orders=open_orders,
        open_orders_value=open_orders_value,
        low_stock_items=low_stock_items,
        top_dishes=top_dishes,
        chart_labels=list(category_totals.keys()),
        chart_values=list(category_totals.values()),
        active_filter=filter_type,
        search_query=request.args.get("q", ""),
    )


@app.route("/pos")
def pos_view():
    if g.current_user is None:
        return redirect("/login")
    _require_roles("admin", "manager", "cashier", "waiter", "staff")

    company_id = g.current_user.company_id
    menu_items = MenuItem.query.filter_by(company_id=company_id, available=True).order_by(MenuItem.category.asc(), MenuItem.name.asc()).all()
    menu_categories = sorted({m.category for m in menu_items})
    open_orders = (
        TableOrder.query.filter(
            TableOrder.company_id == company_id,
            TableOrder.status.in_(["Open", "In Kitchen", "Preparing", "Ready"]),
        )
        .order_by(TableOrder.id.desc())
        .all()
    )
    settled_orders = TableOrder.query.filter_by(company_id=company_id, status="Settled").order_by(TableOrder.id.desc()).limit(5).all()
    occupied_labels = {o.table_label for o in open_orders}
    floor_tables = [f"Table {i}" for i in range(1, 9)]

    return render_template(
        "pos.html",
        active_nav="pos",
        menu_items=menu_items,
        menu_categories=menu_categories,
        open_orders=open_orders,
        settled_orders=settled_orders,
        floor_tables=floor_tables,
        occupied_labels=occupied_labels,
    )


@app.route("/pos/create", methods=["POST"])
def pos_create_order():
    if g.current_user is None:
        return redirect("/login")
    _require_roles("admin", "manager", "cashier", "waiter", "staff")

    company_id = g.current_user.company_id
    table_label = request.form.get("table_label", "").strip()[:40]
    kitchen_note = request.form.get("kitchen_note", "").strip()[:200]
    customer_phone = request.form.get("customer_phone", "").strip()[:30]
    customer_name = request.form.get("customer_name", "").strip()[:100]

    if not table_label:
        flash("Select a table or channel.")
        return redirect("/pos")

    menu_map = {m.id: m for m in MenuItem.query.filter_by(company_id=company_id, available=True).all()}
    selected_items = []
    subtotal = 0.0

    for item_id, menu_item in menu_map.items():
        raw_qty = request.form.get(f"qty_{item_id}", "0").strip()
        try:
            qty = int(raw_qty)
        except ValueError:
            qty = 0
        if qty > 0:
            qty = min(qty, 50)
            subtotal += round(menu_item.price * qty, 2)
            selected_items.append({"menu_item_id": item_id, "name": menu_item.name, "qty": qty, "price": menu_item.price})

    if not selected_items:
        flash("Tap at least one dish to send a KOT.")
        return redirect("/pos")

    discount = min(_parse_non_negative_float(request.form.get("discount", "0")), subtotal)
    if discount > subtotal * 0.15 and g.current_user.role not in ("admin", "manager"):
        flash("Discounts over 15% require Manager or Owner approval.")
        return redirect("/pos")

    tax_pct = min(_parse_non_negative_float(request.form.get("tax_pct", "0")), 30.0)
    taxable = max(0.0, subtotal - discount)
    tax_amount = round(taxable * (tax_pct / 100.0), 2)
    total_amount = round(taxable + tax_amount, 2)

    if customer_phone:
        existing_cust = Customer.query.filter_by(company_id=company_id, phone=customer_phone).first()
        if not existing_cust:
            db.session.add(Customer(company_id=company_id, name=customer_name or "Guest", phone=customer_phone, points=0, total_spent=0.0, visits=0))

    order = TableOrder(
        company_id=company_id,
        table_label=table_label,
        items_json=json.dumps(selected_items),
        kitchen_note=kitchen_note,
        customer_phone=customer_phone,
        subtotal=round(subtotal, 2),
        discount_amount=round(discount, 2),
        tax_amount=tax_amount,
        payment_method="Cash",
        total_amount=total_amount,
        status="In Kitchen",
        created_by=g.current_user.name,
        created_at=datetime.now().strftime("%d %b %Y, %I:%M %p"),
    )
    db.session.add(order)
    db.session.flush()
    _log_audit(company_id, g.current_user, "KOT Created", f"{table_label} · KOT #{order.id} · PKR {total_amount:,.0f}")
    db.session.commit()
    flash(f"KOT #{order.id} sent to kitchen for {table_label}.")
    return redirect("/pos")


@app.route("/pos/status/<int:order_id>", methods=["POST"])
def pos_update_status(order_id):
    if g.current_user is None:
        return redirect("/login")
    order = db.session.get(TableOrder, order_id)
    if order is None:
        abort(404)
    if order.company_id != g.current_user.company_id:
        abort(403)

    new_status = request.form.get("status", "").strip()
    if new_status in ("Preparing", "Ready") and order.status in ("Open", "In Kitchen", "Preparing"):
        order.status = new_status
        db.session.commit()

    next_url = request.form.get("next", "/pos")
    return redirect("/kds" if next_url == "/kds" else "/pos")


@app.route("/pos/void/<int:order_id>", methods=["POST"])
def pos_void_order(order_id):
    if g.current_user is None:
        return redirect("/login")
    _require_roles("admin", "manager")

    order = db.session.get(TableOrder, order_id)
    if order is None:
        abort(404)
    if order.company_id != g.current_user.company_id:
        abort(403)

    if order.status != "Settled":
        order.status = "Voided"
        _log_audit(g.current_user.company_id, g.current_user, "Order Voided", f"Voided {order.table_label} KOT #{order.id} (PKR {order.total_amount:,.0f})")
        db.session.commit()
        flash(f"KOT #{order.id} voided and logged in Audit Trail.")
    return redirect("/pos")


@app.route("/pos/receipt/<int:order_id>")
def pos_receipt(order_id):
    if g.current_user is None:
        return redirect("/login")
    _require_roles("admin", "manager", "cashier", "staff")
    order = db.session.get(TableOrder, order_id)
    if order is None:
        abort(404)
    if order.company_id != g.current_user.company_id:
        abort(403)
    return render_template("receipt.html", order=order)


@app.route("/pos/settle/<int:order_id>", methods=["POST"])
def pos_settle_order(order_id):
    if g.current_user is None:
        return redirect("/login")
    _require_roles("admin", "manager", "cashier", "staff")

    order = db.session.get(TableOrder, order_id)
    if order is None:
        abort(404)
    if order.company_id != g.current_user.company_id:
        abort(403)
    if order.status == "Settled":
        return redirect("/pos")

    payment_method = request.form.get("payment_method", "Cash").strip()
    if payment_method not in VALID_PAYMENT_METHODS:
        payment_method = "Cash"

    order.payment_method = payment_method
    order.status = "Settled"

    if order.customer_phone:
        cust = Customer.query.filter_by(company_id=order.company_id, phone=order.customer_phone).first()
        if cust:
            cust.visits += 1
            cust.total_spent = round(cust.total_spent + order.total_amount, 2)
            cust.points += int(order.total_amount // 100)

    channel = "Takeaway & Delivery" if any(k in order.table_label.lower() for k in ("takeaway", "delivery")) else "Dine-In Sales"
    db.session.add(
        Expense(
            user_id=g.current_user.id,
            company_id=g.current_user.company_id,
            trans_type="Income",
            amount=order.total_amount,
            category=channel,
            status="Paid",
            note=f"{payment_method} · POS {order.table_label} (#{order.id})",
            date=datetime.now().strftime("%d %b %Y, %I:%M %p"),
        )
    )
    _log_audit(g.current_user.company_id, g.current_user, "Bill Settled", f"{order.table_label} #{order.id} · {payment_method} · PKR {order.total_amount:,.0f}")
    db.session.commit()
    flash(f"{order.table_label} settled via {payment_method} (+PKR {order.total_amount:,.0f}).")
    return redirect("/pos")


@app.route("/kds")
def kds_view():
    if g.current_user is None:
        return redirect("/login")
    tickets = (
        TableOrder.query.filter(
            TableOrder.company_id == g.current_user.company_id,
            TableOrder.status.in_(["Open", "In Kitchen", "Preparing", "Ready"]),
        )
        .order_by(TableOrder.id.asc())
        .all()
    )
    return render_template("kds.html", active_nav="kds", tickets=tickets)


@app.route("/menu", methods=["GET", "POST"])
def menu_view():
    if g.current_user is None:
        return redirect("/login")
    _require_roles("admin", "manager", "cashier", "waiter", "staff")

    company_id = g.current_user.company_id
    if request.method == "POST":
        _require_roles("admin", "manager")
        name = request.form.get("name", "").strip()[:100]
        category = request.form.get("category", "").strip()[:60]
        price = _parse_positive_float(request.form.get("price", ""))
        if not name or not category or price is None:
            flash("Provide dish name, category, and positive price.")
        else:
            db.session.add(MenuItem(company_id=company_id, name=name, category=category, price=price, available=True))
            _log_audit(company_id, g.current_user, "Menu Item Added", f"{name} ({category}) · PKR {price:,.0f}")
            db.session.commit()
            flash(f"{name} added to menu.")
        return redirect("/menu")

    items = MenuItem.query.filter_by(company_id=company_id).order_by(MenuItem.category.asc(), MenuItem.name.asc()).all()
    return render_template("menu.html", active_nav="menu", items=items)


@app.route("/menu/toggle/<int:item_id>", methods=["POST"])
def menu_toggle(item_id):
    if g.current_user is None:
        return redirect("/login")
    _require_roles("admin", "manager")
    item = db.session.get(MenuItem, item_id)
    if item is None:
        abort(404)
    if item.company_id != g.current_user.company_id:
        abort(403)
    item.available = not item.available
    db.session.commit()
    return redirect("/menu")


@app.route("/menu/delete/<int:item_id>", methods=["POST"])
def menu_delete(item_id):
    if g.current_user is None:
        return redirect("/login")
    _require_roles("admin", "manager")
    item = db.session.get(MenuItem, item_id)
    if item is None:
        abort(404)
    if item.company_id != g.current_user.company_id:
        abort(403)
    _log_audit(g.current_user.company_id, g.current_user, "Menu Item Removed", item.name)
    db.session.delete(item)
    db.session.commit()
    return redirect("/menu")


@app.route("/customers", methods=["GET", "POST"])
def customers_view():
    if g.current_user is None:
        return redirect("/login")
    _require_roles("admin", "manager", "cashier", "staff")

    company_id = g.current_user.company_id
    if request.method == "POST":
        name = request.form.get("name", "").strip()[:100]
        phone = request.form.get("phone", "").strip()[:30]
        if not name or not phone:
            flash("Enter customer name and phone number.")
        elif Customer.query.filter_by(company_id=company_id, phone=phone).first():
            flash("Customer with this phone already exists.")
        else:
            db.session.add(Customer(company_id=company_id, name=name, phone=phone, points=0, total_spent=0.0, visits=0))
            db.session.commit()
            flash(f"{name} added to CRM.")
        return redirect("/customers")

    customers = Customer.query.filter_by(company_id=company_id).order_by(Customer.total_spent.desc()).all()
    return render_template("customers.html", active_nav="customers", customers=customers)


@app.route("/inventory")
def inventory_view():
    if g.current_user is None:
        return redirect("/login")
    _require_roles("admin", "manager", "cashier", "staff")

    items = InventoryItem.query.filter_by(company_id=g.current_user.company_id).order_by((InventoryItem.stock_qty <= InventoryItem.min_qty).desc(), InventoryItem.name.asc()).all()
    total_stock_value = sum(i.stock_qty * i.unit_cost for i in items)
    return render_template("inventory.html", active_nav="inventory", items=items, total_stock_value=total_stock_value)


@app.route("/inventory/add", methods=["POST"])
def inventory_add():
    if g.current_user is None:
        return redirect("/login")
    _require_roles("admin", "manager")

    name = request.form.get("name", "").strip()[:100]
    unit = request.form.get("unit", "kg").strip()[:20]
    stock_qty = _parse_positive_float(request.form.get("stock_qty", ""))
    min_qty = _parse_positive_float(request.form.get("min_qty", ""))
    unit_cost = _parse_positive_float(request.form.get("unit_cost", ""))

    if not name or stock_qty is None or min_qty is None or unit_cost is None:
        flash("Provide valid item name, quantity, min threshold, and unit cost.")
        return redirect("/inventory")

    db.session.add(InventoryItem(company_id=g.current_user.company_id, name=name, unit=unit, stock_qty=stock_qty, min_qty=min_qty, unit_cost=unit_cost))
    db.session.commit()
    flash(f"{name} added to kitchen inventory.")
    return redirect("/inventory")


@app.route("/inventory/restock/<int:item_id>", methods=["POST"])
def inventory_restock(item_id):
    if g.current_user is None:
        return redirect("/login")
    _require_roles("admin", "manager")

    item = db.session.get(InventoryItem, item_id)
    if item is None:
        abort(404)
    if item.company_id != g.current_user.company_id:
        abort(403)

    qty = _parse_positive_float(request.form.get("qty", ""))
    pay_status = request.form.get("status", "Paid").strip()
    if pay_status not in VALID_STATUSES:
        pay_status = "Paid"
    if qty is None:
        flash("Enter a valid restock quantity.")
        return redirect("/inventory")

    item.stock_qty = round(item.stock_qty + qty, 2)
    purchase_cost = round(qty * item.unit_cost, 2)
    db.session.add(
        Expense(
            user_id=g.current_user.id,
            company_id=g.current_user.company_id,
            trans_type="Expense",
            amount=purchase_cost,
            category="Produce & Groceries" if "rice" in item.name.lower() else "Meat & Poultry" if "chicken" in item.name.lower() or "mutton" in item.name.lower() else "Dairy & Dry Goods",
            status=pay_status,
            note=f"Restock: {qty} {item.unit} {item.name}",
            date=datetime.now().strftime("%d %b %Y, %I:%M %p"),
        )
    )
    _log_audit(g.current_user.company_id, g.current_user, "Inventory Restocked", f"{qty} {item.unit} {item.name} · PKR {purchase_cost:,.0f}")
    db.session.commit()
    flash(f"Restocked {qty} {item.unit} of {item.name}.")
    return redirect("/inventory")


@app.route("/inventory/consume/<int:item_id>", methods=["POST"])
def inventory_consume(item_id):
    if g.current_user is None:
        return redirect("/login")
    _require_roles("admin", "manager", "kitchen")
    item = db.session.get(InventoryItem, item_id)
    if item is None:
        abort(404)
    if item.company_id != g.current_user.company_id:
        abort(403)
    qty = _parse_positive_float(request.form.get("qty", ""))
    if qty is not None:
        item.stock_qty = max(0.0, round(item.stock_qty - qty, 2))
        db.session.commit()
    return redirect("/inventory")


@app.route("/closing", methods=["GET", "POST"])
def closing_view():
    if g.current_user is None:
        return redirect("/login")
    _require_roles("admin", "manager", "cashier", "staff")

    company_id = g.current_user.company_id
    entries = Expense.query.filter_by(company_id=company_id).all()
    cash_sales = sum(t.amount for t in entries if t.trans_type == "Income" and "card" not in (t.note or "").lower() and "online" not in (t.note or "").lower())
    card_online_sales = sum(t.amount for t in entries if t.trans_type == "Income" and ("card" in (t.note or "").lower() or "online" in (t.note or "").lower()))
    paid_expenses = sum(t.amount for t in entries if t.trans_type == "Expense" and t.status == "Paid")

    if request.method == "POST":
        opening_float = _parse_non_negative_float(request.form.get("opening_float", "0"))
        actual_cash = _parse_positive_float(request.form.get("actual_cash", ""))
        note = request.form.get("note", "").strip()[:200]
        if actual_cash is None:
            flash("Enter the actual counted cash amount.")
            return redirect("/closing")

        expected_cash = round(opening_float + cash_sales - paid_expenses, 2)
        variance = round(actual_cash - expected_cash, 2)
        db.session.add(
            ShiftClosing(
                company_id=company_id,
                closed_by=g.current_user.name,
                opening_float=opening_float,
                expected_cash=expected_cash,
                actual_cash=actual_cash,
                variance=variance,
                note=note,
                closed_at=datetime.now().strftime("%d %b %Y, %I:%M %p"),
            )
        )
        _log_audit(company_id, g.current_user, "Shift Closed", f"Z-Report variance: PKR {variance:,.0f}")
        db.session.commit()
        flash("Shift Z-Report saved.")
        return redirect("/closing")

    closings = ShiftClosing.query.filter_by(company_id=company_id).order_by(ShiftClosing.id.desc()).limit(10).all()
    return render_template("closing.html", active_nav="closing", cash_sales=cash_sales, card_online_sales=card_online_sales, paid_expenses=paid_expenses, closings=closings)


@app.route("/audit")
def audit_view():
    if g.current_user is None:
        return redirect("/login")
    _require_roles("admin", "manager")
    logs = AuditLog.query.filter_by(company_id=g.current_user.company_id).order_by(AuditLog.id.desc()).limit(50).all()
    return render_template("audit.html", active_nav="audit", logs=logs)


@app.route("/add", methods=["POST"])
def add_transaction():
    if g.current_user is None:
        return redirect("/login")
    _require_roles("admin", "manager", "cashier", "staff")

    trans_type = request.form.get("type", "").strip()
    category = request.form.get("category", "").strip()[:100]
    status = request.form.get("status", "Paid").strip()
    note = request.form.get("note", "").strip()[:200]
    amount = _parse_positive_float(request.form.get("amount", ""))

    if trans_type not in VALID_TRANS_TYPES or not category or amount is None:
        flash("Provide a valid type, category, and positive amount.")
        return redirect("/")

    if status not in VALID_STATUSES or trans_type == "Income":
        status = "Paid"

    db.session.add(
        Expense(
            user_id=g.current_user.id,
            company_id=g.current_user.company_id,
            trans_type=trans_type,
            amount=amount,
            category=category,
            status=status,
            note=note,
            date=datetime.now().strftime("%d %b %Y, %I:%M %p"),
        )
    )
    db.session.commit()
    return redirect("/")


@app.route("/mark_paid/<int:trans_id>", methods=["POST"])
def mark_paid(trans_id):
    if g.current_user is None:
        return redirect("/login")
    _require_roles("admin", "manager")
    entry = db.session.get(Expense, trans_id)
    if entry is None:
        abort(404)
    if entry.company_id != g.current_user.company_id:
        abort(403)
    entry.status = "Paid"
    _log_audit(g.current_user.company_id, g.current_user, "Supplier Bill Paid", f"{entry.category} · PKR {entry.amount:,.0f}")
    db.session.commit()
    return redirect("/")


@app.route("/delete/<int:trans_id>", methods=["POST"])
def delete_transaction(trans_id):
    if g.current_user is None:
        return redirect("/login")
    _require_roles("admin", "manager")
    entry = db.session.get(Expense, trans_id)
    if entry is None:
        abort(404)
    if entry.company_id != g.current_user.company_id:
        abort(403)
    _log_audit(g.current_user.company_id, g.current_user, "Ledger Entry Deleted", f"{entry.category} · PKR {entry.amount:,.0f}")
    db.session.delete(entry)
    db.session.commit()
    return redirect("/")


@app.route("/reset", methods=["POST"])
def reset_data():
    if g.current_user is None:
        return redirect("/login")
    _require_roles("admin")
    Expense.query.filter_by(company_id=g.current_user.company_id).delete()
    _log_audit(g.current_user.company_id, g.current_user, "Ledger Reset", "All ledger entries cleared")
    db.session.commit()
    return redirect("/")


@app.route("/export_csv")
def export_csv():
    if g.current_user is None:
        return redirect("/login")
    _require_roles("admin", "manager", "cashier", "staff")

    entries = Expense.query.filter_by(company_id=g.current_user.company_id).order_by(Expense.id.desc()).all()
    si = StringIO()
    cw = csv.writer(si)
    cw.writerow(["ID", "Type", "Category", "Amount (PKR)", "Status", "Note", "Date", "Logged By"])
    for exp in entries:
        cw.writerow([
            exp.id,
            _sanitize_csv_cell(exp.trans_type),
            _sanitize_csv_cell(exp.category),
            exp.amount,
            _sanitize_csv_cell(exp.status),
            _sanitize_csv_cell(exp.note),
            _sanitize_csv_cell(exp.date),
            _sanitize_csv_cell(exp.user.name if exp.user else exp.user_id),
        ])

    output = make_response(si.getvalue())
    output.headers["Content-Disposition"] = "attachment; filename=restaurant_closing_report.csv"
    output.headers["Content-Type"] = "text/csv; charset=utf-8"
    return output


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        company_name = request.form.get("company_name", "").strip()[:100] or "My Restaurant"
        name = request.form.get("name", "").strip()[:100]
        email = request.form.get("email", "").strip().lower()[:120]
        password = request.form.get("password", "")

        if not name or not email or len(password) < 6:
            flash("Enter your name, valid email, and a password of at least 6 characters.")
            return render_template("register.html")
        if User.query.filter_by(email=email).first():
            flash("An account with this email already exists.")
            return render_template("register.html")

        company = Company(name=company_name, business_type="restaurant")
        db.session.add(company)
        db.session.flush()

        new_user = User(name=name, email=email, password=generate_password_hash(password), role="admin", company_id=company.id)
        db.session.add(new_user)
        db.session.flush()
        _seed_company_defaults(company.id)
        db.session.commit()

        flash("Restaurant workspace created. Sign in to continue.")
        return redirect("/login")
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = User.query.filter_by(email=email).first()
        if user and check_password_hash(user.password, password):
            session.clear()
            session["user_id"] = user.id
            threading.Thread(target=send_login_alert, args=(user.name, user.email), daemon=True).start()
            return redirect("/")
        flash("Invalid email or password.")
    return render_template("login.html")


@app.route("/demo-login", methods=["POST"])
def demo_login():
    demo_admin = ensure_demo_company()
    session.clear()
    session["user_id"] = demo_admin.id
    return redirect("/")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect("/login")


@app.route("/add_staff", methods=["GET", "POST"])
def add_staff():
    if g.current_user is None:
        return redirect("/login")
    _require_roles("admin")

    if request.method == "POST":
        name = request.form.get("name", "").strip()[:100]
        email = request.form.get("email", "").strip().lower()[:120]
        password = request.form.get("password", "")
        role = request.form.get("role", "cashier").strip().lower()
        if role not in ("manager", "cashier", "waiter", "kitchen"):
            role = "cashier"

        if not name or not email or len(password) < 6:
            flash("Provide name, email, and a password of at least 6 characters.")
        elif User.query.filter_by(email=email).first():
            flash("A user with this email already exists.")
        else:
            db.session.add(User(name=name, email=email, password=generate_password_hash(password), role=role, company_id=g.current_user.company_id))
            _log_audit(g.current_user.company_id, g.current_user, "Staff Added", f"{name} ({role})")
            db.session.commit()
            flash(f"Staff member {name} ({role}) added.")
            return redirect("/add_staff")

    team = User.query.filter_by(company_id=g.current_user.company_id).order_by(User.id.asc()).all()
    return render_template("add_staff.html", active_nav="staff", team=team)


if __name__ == "__main__":
    app.run(debug=False)
