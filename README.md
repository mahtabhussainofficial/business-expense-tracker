# TableLedger — Restaurant Operations & Finance Admin Panel

A multi-tenant **Flask + SQLAlchemy** admin dashboard built specifically for restaurants to manage daily cash closing (galla), kitchen purchasing, food cost percentage, pending supplier bills, and staff accountability.

## Restaurant Problems Solved

- **Daily Galla & Net Cash Tracking:** Separate Dine-In, Takeaway & Delivery revenue from kitchen purchasing, wages, utilities, and wastage.
- **Food Cost % Monitoring:** Automatically calculates ingredient & wastage cost against total sales and flags when food cost exceeds 35%.
- **Pending Supplier Bills (Udhaar):** Track unpaid supplier invoices (`Pending` vs `Paid`) and settle them in one click.
- **Role-Based Staff Accountability:** Admin vs Staff roles with per-company tenant isolation, `Logged By` audit trail, and team management.
- **Safe Closing Exports:** Export daily closing reports to CSV with formula-injection sanitization.

## Security

- `HttpOnly`, `SameSite=Lax` session cookies and `werkzeug.security` password hashing.
- Timing-safe CSRF token validation (`hmac.compare_digest`) on all state-changing routes.
- Input validation for positive finite amounts, email uniqueness, and tenant-scoped authorization.

## Run Locally

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
python flask_app.py
```

Open <http://localhost:5000> and click **Continue as Demo Restaurant Admin** to explore pre-seeded restaurant data.
