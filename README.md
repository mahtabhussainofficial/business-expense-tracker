# ServeFlow — Restaurant POS & Ops

> A multi-tenant, role-based **restaurant POS and operations** web app built with **Flask** and **SQLAlchemy**. ServeFlow (also branded in the UI as ServeFlow) helps restaurants run daily service (POS/KDS), manage menus and inventory, track cash flow and supplier bills, close shifts with Z-style summaries, and keep an audit trail — with tenant isolation per company/workspace.

- Front-of-house and cashier workflows (POS, tables/floors, discounts, tax, receipts)
- Kitchen display flow (KDS ticket statuses)
- Menu + availability controls
- Inventory tracking with low-stock alerts and restock logging
- Customer CRM (loyalty points/visit tracking from settled orders)
- Expense/ledger tracking with pending supplier bills and CSV export
- Shift closing (Z-report style summary) and audit logs
- Multi-tenant model: each company (restaurant workspace) is isolated in data

The repository also includes a small standalone CLI utility (`EXPENSE_TRACER.PY`) that stores data in a JSON file — a lightweight offline demo tool separate from the web app.

---

## Key Features

### Operations
- **Point of Sale (POS):** Create orders by table/channel, build line items from the menu, apply discounts (with role restrictions), tax, notes, and customer phone. Send orders to kitchen (KOT flow).
- **Kitchen Display System (KDS):** View and advance ticket statuses (e.g. Open/In Kitchen/Preparing/Ready flow in the UI).
- **Menu Management:** Add dishes, categorize, toggle availability, remove items (admin/manager controls).
- **Inventory Management:** Track stock by unit, min thresholds, unit cost, restock with optional “Paid/Pending” accounting entries, consumption adjustments, and low-stock highlighting.
- **Customers (CRM):** Store customers, track visits/spend/points influenced by settled POS orders.

### Finance & Reporting
- **Ledger (Income/Expense):** Record transactions with categories, notes, status (Paid/Pending for expenses), and “Logged By” attribution.
- **Dashboard Analytics:** Income/expense/balance, food cost % (based on configured food-cost categories), pending supplier totals, open orders value, top-selling dishes (from non-voided orders), category breakdown.
- **Pending Bills:** Flag expenses as Pending and mark Paid (admin/manager).
- **Shift Closing (Z-Report):** Capture opening float, expected vs actual cash, variance, notes, and store recent closings.
- **CSV Export:** Download a sanitized restaurant closing report (`restaurant_closing_report.csv`) with formula-injection protection for spreadsheet-safe cells.
- **Audit Log:** Track key actions (KOT creation, settlements, voids, restocks, staff changes, resets, etc.) for accountability.

### Security & Access Control
- **Authentication:** Session-based login with hashed passwords (`werkzeug.security`).
- **Roles (enforced in routes):** `admin`, `manager`, `cashier`, `waiter`, `kitchen`, `staff` (see route guards in `flask_app.py`).
- **CSRF protection:** Token required on state-changing requests (`POST/PUT/PATCH/DELETE`) validated with `hmac.compare_digest`.
- **Secure cookies (configurable):** `HttpOnly`, `SameSite=Lax`; `SESSION_COOKIE_SECURE` can be enabled via environment variable.
- **Tenant isolation:** Data is scoped by `company_id` for core restaurant records.

---

## Tech Stack

| Layer | Technology |
|------|------------|
| Web framework | Flask |
| ORM | Flask-SQLAlchemy (SQLAlchemy) |
| Database | SQLite (default local/dev; Vercel uses a temp SQLite path by default) |
| Templates | Jinja2 (HTML templates in `templates/`) |
| Auth/session | Flask session + Werkzeug password hashing |
| Config | `python-dotenv` (`.env`) |
| Deployment target (included) | Vercel via `vercel.json` (Python build for `flask_app.py`) |

> **Note:** `vercel.json` is included for Vercel-style routing/build. For production, you should typically use a managed database (e.g. Postgres) via `DATABASE_URL` and review serverless limitations (filesystem, background threads, etc.).

---

## Project Structure

```text
.
├── flask_app.py                 # Main Flask application (routes, models, demo seed, CSV export, etc.)
├── serveflow_legacy_cli.py      # Legacy standalone CLI demo (JSON file storage; not the web app)
├── serveflow_legacy_cli.md      # Notes for the legacy CLI script
├── requirements.txt             # Python dependencies
├── vercel.json                  # Vercel deployment configuration
├── .env.example                 # Example environment variables
├── templates/                   # Jinja2 templates (dashboard, POS, KDS, inventory, etc.)
├── instance/                    # Local instance data (if used by Flask/SQLite conventions)
├── legacy_expenses_data.json            # Sample data file for the legacy CLI script
└── legacy_expenses_data_copy.json       # Sample data file for the legacy CLI script (copy)
```

---

## Getting Started (Local Development)

### Prerequisites
- Python 3.10+ recommended
- `pip`

### 1) Clone and enter the project

```powershell
cd serveFlow-restaurant-POS-Ops
```

### 2) Create and activate a virtual environment

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

### 3) Install dependencies

```powershell
pip install -r requirements.txt
```

### 4) Configure environment variables

Copy the example file and adjust values as needed:

```powershell
Copy-Item .env.example .env
```

At minimum for local runs you typically want a `FLASK_SECRET_KEY`. See [Environment Variables](#environment-variables) below.

### 5) Run the app

```powershell
python flask_app.py
```

Open: <http://localhost:5000>

You can also click **Continue as Demo Restaurant Admin** on the login page (demo data is seeded automatically when appropriate).

---

## Environment Variables

Configured via environment / `.env` (loaded with `python-dotenv`).

| Variable | Purpose | Notes |
|----------|---------|-------|
| `FLASK_SECRET_KEY` | Secret key for sessions/CSRF | **Required in production** (must be ≥ 32 bytes). If unset in non-production, the app generates a temporary key at runtime. |
| `DATABASE_URL` | SQLAlchemy database URL | Defaults to local SQLite (`sqlite:///database.db`) unless on Vercel, where the app defaults to a temp SQLite file (see `flask_app.py`). Use a persistent DB in production. |
| `SESSION_COOKIE_SECURE` | Mark session cookie `Secure` | Set to `true` when serving over HTTPS. |
| `FLASK_ENV` | Environment hint | Used in secret-key behavior in this codebase (non-production may allow generated secret). |
| `VERCEL` | Platform hint | Affects default DB path and related behavior. |
| `SMTP_SERVER` | SMTP host for login alert emails | Default: `smtp.gmail.com` (only used if SMTP credentials are set). |
| `SMTP_PORT` | SMTP port | Default: `587`. |
| `SMTP_SENDER_EMAIL` | Sender email address | If unset, login alert emails are skipped. |
| `SMTP_SENDER_PASSWORD` | Sender email password/app password | If unset, login alert emails are skipped. |

> **Email alerts:** Login notification emails are sent in a background thread only if both `SMTP_SENDER_EMAIL` and `SMTP_SENDER_PASSWORD` are configured. Failures are logged and do not block login.

---

## Usage Notes (Web App)

- **Demo mode:** Use the demo login button to explore a pre-seeded restaurant workspace (sample menu, inventory, orders, ledger entries, customers, etc.).
- **Registration:** Creates a new company workspace and an admin user (see `/register` flow in `flask_app.py`).
- **Roles:** Navigation and actions are restricted by role (e.g. staff management is admin-only; some void/approval actions require manager/admin).

---

## Legacy CLI Script (`serveflow_legacy_cli.py`)

This repo also includes an older terminal script kept for reference. It is **not** part of ServeFlow (the web app) and does not share its database.

Run:

```powershell
python serveflow_legacy_cli.py
```

> Use the ServeFlow web app (`flask_app.py`) for POS, inventory, ledger, and operations.

---

## Deployment (High-Level)

- The included `vercel.json` configures Vercel to build `flask_app.py` with `@vercel/python` and route requests to it.
- **Production checklist (recommended):**
  - Set a strong `FLASK_SECRET_KEY`
  - Use a persistent `DATABASE_URL` (SQLite on serverless/local temp storage is not suitable for durable data)
  - Set `SESSION_COOKIE_SECURE=true` behind HTTPS
  - Review background work (e.g. email threads) and any filesystem assumptions for your platform

---

## Contributing

Contributions are welcome. Suggested workflow:

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/your-change`)
3. Make changes with clear commit messages
4. Open a pull request describing the motivation and testing done

If you’re reporting bugs, include steps to reproduce, expected vs actual behavior, and environment details (OS, Python version).

---

## License

No license file is currently included in this repository. If you plan to distribute or open-source this project publicly, add a `LICENSE` file (e.g. MIT, Apache-2.0) and update this section accordingly.

---

## Acknowledgements

- Built with Flask, SQLAlchemy, and the Python ecosystem.
- UI templates live under `templates/` and follow the app’s restaurant-first workflows.