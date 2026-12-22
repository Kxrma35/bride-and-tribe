import hmac
import os
from datetime import date, datetime, timedelta, timezone
from functools import wraps
from pathlib import Path
from time import monotonic

import jwt
from dotenv import load_dotenv
from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

# Keys live in the .env at the project root (Docker passes them in directly)
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from db import IntegrityError, get_db, init_db  # noqa: E402  (reads the settings above)
import mpesa  # noqa: E402
import notify  # noqa: E402

app = Flask(__name__)
# Only needed when the page runs on its own dev server; the live site is one origin
CORS(app, origins=["http://localhost:5500", "http://127.0.0.1:5500"])

JWT_SECRET = os.environ["JWT_SECRET"]
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
PAYMENTS_ENABLED = os.environ.get("PAYMENTS_ENABLED", "false").lower() == "true"
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
PUBLIC_FILES = {".html", ".css", ".js", ".jpeg", ".jpg", ".png", ".svg", ".ico", ".txt"}
PAYMENT_ERROR = "Payment could not be started. Please try again shortly."
PENDING_CODES = {"", "4999", "500.001.1001"}  # Safaricom is still processing


# ---------- helpers ----------

def make_token(user):
    payload = {
        "id": user["id"],
        "name": user["name"],
        "email": user["email"],
        "exp": datetime.now(timezone.utc) + timedelta(days=7),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


def json_body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def read_token():
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return None
    try:
        return jwt.decode(header[7:], JWT_SECRET, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None


def current_user():
    claims = read_token()
    if not claims or "id" not in claims:
        return None
    db = get_db()
    user = db.execute("SELECT id, name, email FROM users WHERE id = ?", (claims["id"],)).fetchone()
    db.close()
    return user


def rate_limit(limit, seconds):
    """Limit requests per visitor. Kept in memory, so run a single worker process."""
    def decorator(view):
        hits = {}

        @wraps(view)
        def wrapped(*args, **kwargs):
            now = monotonic()
            visitor = request.headers.get("CF-Connecting-IP") or request.remote_addr
            for key in [k for k, times in hits.items() if now - times[-1] > seconds]:
                hits.pop(key, None)
            recent = [t for t in hits.get(visitor, []) if now - t < seconds]
            if len(recent) >= limit:
                return jsonify({"error": "Too many attempts. Please try again later."}), 429
            hits[visitor] = recent + [now]
            return view(*args, **kwargs)
        return wrapped
    return decorator


def payments_only(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not PAYMENTS_ENABLED:
            return jsonify({"error": "Online payment is not available yet"}), 503
        return view(*args, **kwargs)
    return wrapped


@app.errorhandler(Exception)
def handle_error(e):
    if isinstance(e, HTTPException):
        return (jsonify({"error": e.name}), e.code) if request.path.startswith("/api/") else e
    app.logger.exception("Unhandled error on %s", request.path)
    return jsonify({"error": "Something went wrong. Please try again shortly."}), 500


@app.after_request
def security_headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src https://fonts.gstatic.com; img-src 'self' data:; frame-ancestors 'none'"
    )
    return response


# ---------- pages ----------

@app.route("/")
@app.route("/<path:filename>")
def page(filename="index.html"):
    if filename.startswith("api/") or Path(filename).suffix not in PUBLIC_FILES:
        return jsonify({"error": "Not Found"}), 404
    return send_from_directory(FRONTEND_DIR, filename)


@app.route("/api/config")
def config():
    return jsonify({"payments": PAYMENTS_ENABLED})


# ---------- health ----------

@app.route("/api/health")
def health():
    return jsonify({"ok": True, "service": "bride-and-tribe"})


# ---------- auth ----------

@app.route("/api/auth/register", methods=["POST"])
@rate_limit(10, 3600)
def register():
    data = json_body()
    name = data.get("name", "").strip()
    email = data.get("email", "").strip().lower()
    password = data.get("password", "")
    if not name or not email or not password:
        return jsonify({"error": "Name, email and password are required"}), 400
    if len(password) < 8:
        return jsonify({"error": "Password must be at least 8 characters"}), 400

    db = get_db()
    try:
        user_id = db.insert(
            "INSERT INTO users (name, email, phone, password_hash) VALUES (?,?,?,?)",
            (name, email, data.get("phone"), generate_password_hash(password)),
        )
        db.commit()
        user = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    except IntegrityError:
        return jsonify({"error": "An account with this email already exists"}), 409
    finally:
        db.close()
    return jsonify({"token": make_token(user), "user": {"id": user["id"], "name": name, "email": email}}), 201


@app.route("/api/auth/login", methods=["POST"])
@rate_limit(20, 900)
def login():
    data = json_body()
    db = get_db()
    user = db.execute(
        "SELECT * FROM users WHERE email = ?", (data.get("email", "").strip().lower(),)
    ).fetchone()
    db.close()
    if not user or not check_password_hash(user["password_hash"], data.get("password", "")):
        return jsonify({"error": "Incorrect email or password"}), 401
    return jsonify({
        "token": make_token(user),
        "user": {"id": user["id"], "name": user["name"], "email": user["email"]},
    })


# ---------- dresses ----------

@app.route("/api/dresses")
def list_dresses():
    category = request.args.get("category")
    designer = request.args.get("designer")
    sql = "SELECT * FROM dresses WHERE 1=1"
    params = []
    if category:
        sql += " AND category = ?"
        params.append(category)
    if designer:
        sql += " AND designer = ?"
        params.append(designer)
    db = get_db()
    rows = db.execute(sql + " ORDER BY id", params).fetchall()
    db.close()
    return jsonify({"dresses": [dict(r) for r in rows]})


@app.route("/api/dresses/<int:dress_id>")
def get_dress(dress_id):
    db = get_db()
    row = db.execute("SELECT * FROM dresses WHERE id = ?", (dress_id,)).fetchone()
    db.close()
    if not row:
        return jsonify({"error": "Dress not found"}), 404
    return jsonify({"dress": dict(row)})


# ---------- testimonials ----------

@app.route("/api/testimonials")
def testimonials():
    db = get_db()
    rows = db.execute("SELECT * FROM testimonials ORDER BY id").fetchall()
    db.close()
    return jsonify({"testimonials": [dict(r) for r in rows]})


# ---------- M-Pesa ----------

@app.route("/api/mpesa/pay", methods=["POST"])
@payments_only
def mpesa_pay():
    user = current_user()
    if not user:
        return jsonify({"error": "Sign in to continue"}), 401
    data = json_body()
    dress_id = data.get("dressId")
    phone = data.get("phone")
    order_type = data.get("orderType", "deposit")
    if not dress_id or not phone:
        return jsonify({"error": "Dress and phone number are required"}), 400
    try:
        phone = mpesa.normalize_phone(phone)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    db = get_db()
    dress = db.execute("SELECT * FROM dresses WHERE id = ?", (dress_id,)).fetchone()
    if not dress:
        db.close()
        return jsonify({"error": "Dress not found"}), 404

    amount = dress["price_kes"] if order_type == "full" else -(-dress["price_kes"] * 3 // 10)

    order_id = None
    try:
        order_id = db.insert(
            "INSERT INTO orders (user_id, dress_id, amount_kes, order_type, phone) VALUES (?,?,?,?,?)",
            (user["id"], dress_id, amount, order_type, phone),
        )
        db.commit()
        result = mpesa.stk_push(phone, amount, f"BT-{order_id}")
        db.execute(
            "UPDATE orders SET checkout_request_id = ? WHERE id = ?",
            (result["CheckoutRequestID"], order_id),
        )
        db.commit()
        return jsonify({
            "orderId": order_id,
            "message": result.get("CustomerMessage", "Check your phone to complete payment"),
            "amount": amount,
        })
    except Exception:
        app.logger.exception("Dress payment could not be started")
        db.rollback()
        if order_id:
            db.execute("UPDATE orders SET status = 'failed' WHERE id = ?", (order_id,))
            db.commit()
        return jsonify({"error": PAYMENT_ERROR}), 502
    finally:
        db.close()


@app.route("/api/mpesa/callback", methods=["POST"])
def mpesa_callback():
    body = json_body()
    cb = body.get("Body", {}).get("stkCallback")
    if cb:
        receipt = None
        if cb.get("ResultCode") == 0:
            for item in cb.get("CallbackMetadata", {}).get("Item", []):
                if item.get("Name") == "MpesaReceiptNumber":
                    receipt = item.get("Value")
        db = get_db()
        order = db.execute(
            "SELECT * FROM orders WHERE checkout_request_id = ?", (cb.get("CheckoutRequestID"),)
        ).fetchone()
        if order:
            set_order_status(db, order, "paid" if cb.get("ResultCode") == 0 else "failed", receipt)
        db.close()
    return jsonify({"ResultCode": 0, "ResultDesc": "Accepted"})


def set_order_status(db, order, status, receipt=None):
    """Record a payment result and confirm the linked appointment once paid."""
    db.execute(
        "UPDATE orders SET status = ?, mpesa_receipt = COALESCE(?, mpesa_receipt) WHERE id = ?",
        (status, receipt, order["id"]),
    )
    if status == "paid" and order["appointment_id"]:
        db.execute(
            "UPDATE appointments SET status = 'confirmed' WHERE id = ?", (order["appointment_id"],)
        )
    db.commit()


def refresh_order_status(db, order):
    """Ask Safaricom about a pending order. Returns its latest known status."""
    if order["status"] != "pending" or not order["checkout_request_id"]:
        return order["status"]
    try:
        code = str(mpesa.stk_query(order["checkout_request_id"]).get("ResultCode", ""))
    except Exception:
        app.logger.exception("M-Pesa status check failed for order %s", order["id"])
        return "pending"
    if code in PENDING_CODES:
        return "pending"
    status = "paid" if code == "0" else "failed"
    set_order_status(db, order, status)
    return status


@app.route("/api/mpesa/status/<int:order_id>")
def mpesa_status(order_id):
    user = current_user()
    if not user:
        return jsonify({"error": "Sign in to continue"}), 401
    db = get_db()
    try:
        order = db.execute(
            "SELECT * FROM orders WHERE id = ? AND user_id = ?", (order_id, user["id"])
        ).fetchone()
        if not order:
            return jsonify({"error": "Order not found"}), 404
        status = refresh_order_status(db, order)
        return jsonify({"order": {"id": order_id, "status": status, "amount_kes": order["amount_kes"]}})
    finally:
        db.close()


# ---------- Appointment bookings (KES 5,000 reservation) ----------

BOOKING_FEE_KES = 5000
# Form fields and the longest value we keep for each
BOOKING_FIELDS = {"name": 100, "phone": 30, "email": 200, "date": 10, "time": 20, "notes": 1000}


def read_booking(data):
    """Check the booking form and return clean values, or raise ValueError."""
    booking = {
        field: str(data.get(field) or "").strip()[:limit]
        for field, limit in BOOKING_FIELDS.items()
    }
    if not booking["name"] or not booking["phone"]:
        raise ValueError("Name and phone number are required")
    if len([c for c in booking["phone"] if c.isdigit()]) < 9:
        raise ValueError("Enter a valid phone number")
    if booking["date"]:
        try:
            chosen = date.fromisoformat(booking["date"])
        except ValueError:
            raise ValueError("Choose a valid date") from None
        if chosen < date.today():
            raise ValueError("Choose a date from today onwards")
    return booking


def save_appointment(db, booking, status):
    return db.insert(
        """INSERT INTO appointments (name, phone, email, preferred_date, time_slot, notes, status)
           VALUES (?,?,?,?,?,?,?)""",
        (booking["name"], booking["phone"], booking["email"], booking["date"],
         booking["time"], booking["notes"], status),
    )


@app.route("/api/bookings", methods=["POST"])
@rate_limit(10, 3600)
def booking_request():
    try:
        booking = read_booking(json_body())
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    db = get_db()
    try:
        save_appointment(db, booking, "requested")
        db.commit()
    finally:
        db.close()
    notify.booking_alert(booking)
    return jsonify({"ok": True}), 201


@app.route("/api/bookings/pay", methods=["POST"])
@rate_limit(10, 3600)
@payments_only
def booking_pay():
    data = json_body()
    try:
        booking = read_booking(data)
        mpesa_phone = mpesa.normalize_phone(data.get("mpesaPhone") or booking["phone"])
    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    user = current_user()
    order_id = None
    db = get_db()
    try:
        appointment_id = save_appointment(db, booking, "unpaid")
        order_id = db.insert(
            """INSERT INTO orders (user_id, appointment_id, amount_kes, order_type, phone)
               VALUES (?,?,?,?,?)""",
            (user["id"] if user else None, appointment_id, BOOKING_FEE_KES, "booking", mpesa_phone),
        )
        db.commit()

        result = mpesa.stk_push(mpesa_phone, BOOKING_FEE_KES, f"BT-A{order_id}")
        db.execute(
            "UPDATE orders SET checkout_request_id = ? WHERE id = ?",
            (result["CheckoutRequestID"], order_id),
        )
        db.commit()
        return jsonify({"orderId": order_id, "amount": BOOKING_FEE_KES})
    except Exception:
        app.logger.exception("Booking payment could not be started")
        db.rollback()
        if order_id:
            db.execute("UPDATE orders SET status = 'failed' WHERE id = ?", (order_id,))
            db.commit()
        return jsonify({"error": PAYMENT_ERROR}), 502
    finally:
        db.close()


@app.route("/api/bookings/status/<int:order_id>")
def booking_status(order_id):
    db = get_db()
    try:
        order = db.execute(
            "SELECT * FROM orders WHERE id = ? AND order_type = 'booking'", (order_id,)
        ).fetchone()
        if not order:
            return jsonify({"error": "Booking not found"}), 404
        status = refresh_order_status(db, order)
        return jsonify({"order": {"id": order_id, "status": status, "amount_kes": order["amount_kes"]}})
    finally:
        db.close()


@app.route("/api/orders")
def my_orders():
    user = current_user()
    if not user:
        return jsonify({"error": "Sign in to continue"}), 401
    db = get_db()
    rows = db.execute(
        """SELECT o.id, o.amount_kes, o.order_type, o.status, o.mpesa_receipt, o.created_at,
                  d.name AS dress_name, d.designer
           FROM orders o JOIN dresses d ON d.id = o.dress_id
           WHERE o.user_id = ? ORDER BY o.created_at DESC""",
        (user["id"],),
    ).fetchall()
    db.close()
    return jsonify({"orders": [dict(r) for r in rows]})


# ---------- Staff bookings page ----------

@app.route("/api/admin/login", methods=["POST"])
@rate_limit(10, 900)
def admin_login():
    data = json_body()
    if not ADMIN_PASSWORD:
        return jsonify({"error": "Set ADMIN_PASSWORD in .env to use this page"}), 503
    if not hmac.compare_digest(str(data.get("password", "")).encode(), ADMIN_PASSWORD.encode()):
        return jsonify({"error": "Incorrect password"}), 401
    token = jwt.encode(
        {"role": "admin", "exp": datetime.now(timezone.utc) + timedelta(hours=12)},
        JWT_SECRET, algorithm="HS256",
    )
    return jsonify({"token": token})


@app.route("/api/admin/bookings")
def admin_bookings():
    if (read_token() or {}).get("role") != "admin":
        return jsonify({"error": "Sign in to continue"}), 401
    db = get_db()
    rows = db.execute(
        """SELECT a.id, a.name, a.phone, a.email, a.preferred_date, a.time_slot, a.notes,
                  a.status, a.created_at, o.id AS order_id, o.status AS payment, o.amount_kes, o.mpesa_receipt
           FROM appointments a LEFT JOIN orders o ON o.appointment_id = a.id
           ORDER BY a.id DESC LIMIT 200"""
    ).fetchall()
    db.close()
    bookings = [dict(r) for r in rows]
    for b in bookings:  # both databases store UTC
        b["created_at"] = str(b["created_at"]).replace(" ", "T")[:19] + "Z"
    return jsonify({"bookings": bookings})


init_db()
if __name__ == "__main__":
    app.run(debug=True, port=5000)
