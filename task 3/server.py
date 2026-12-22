import json
import os
import re
import secrets
import sqlite3
from datetime import date, datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parent
DATABASE = Path(os.environ.get("BAKERY_DB_PATH", ROOT / "data" / "orders.sqlite3"))
MAX_REQUEST_BYTES = 32_768
PHONE_PATTERN = re.compile(r"^[+\d() .-]{7,30}$")


def connect_database():
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize_database():
    with connect_database() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS bookings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_name TEXT NOT NULL,
                phone TEXT NOT NULL,
                request_type TEXT NOT NULL,
                requested_date TEXT NOT NULL,
                size TEXT NOT NULL,
                preferred_time TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                confirmation_token TEXT UNIQUE
            );

            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_name TEXT NOT NULL,
                phone TEXT NOT NULL,
                fulfillment TEXT NOT NULL,
                address TEXT NOT NULL DEFAULT '',
                subtotal INTEGER NOT NULL,
                tax INTEGER NOT NULL,
                delivery_fee INTEGER NOT NULL,
                total INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS order_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
                product_id INTEGER NOT NULL,
                product_name TEXT NOT NULL,
                quantity INTEGER NOT NULL,
                unit_price INTEGER NOT NULL
            );
            """
        )
        booking_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(bookings)")
        }
        if "confirmation_token" not in booking_columns:
            connection.execute("ALTER TABLE bookings ADD COLUMN confirmation_token TEXT")
        for row in connection.execute(
            "SELECT id FROM bookings WHERE confirmation_token IS NULL"
        ):
            connection.execute(
                "UPDATE bookings SET confirmation_token = ? WHERE id = ?",
                (secrets.token_hex(8).upper(), row["id"]),
            )
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_bookings_confirmation_token "
            "ON bookings(confirmation_token)"
        )


def text_field(payload, field, label, maximum, required=True):
    value = payload.get(field)
    if not isinstance(value, str):
        raise ValueError("{} is required.".format(label))
    value = value.strip()
    if required and not value:
        raise ValueError("{} is required.".format(label))
    if len(value) > maximum:
        raise ValueError("{} must be {} characters or fewer.".format(label, maximum))
    return value


def validate_phone(value):
    digit_count = sum(character.isdigit() for character in value)
    if not PHONE_PATTERN.fullmatch(value) or not 7 <= digit_count <= 15:
        raise ValueError("Enter a valid phone or WhatsApp number.")


def utc_timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class BakeryRequestHandler(BaseHTTPRequestHandler):
    server_version = "BakeryDemo/1.0"

    def send_json(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        content_length = self.headers.get("Content-Length")
        if content_length is None:
            raise ValueError("A JSON request body is required.")
        try:
            length = int(content_length)
        except ValueError:
            raise ValueError("Invalid request size.") from None
        if length < 1 or length > MAX_REQUEST_BYTES:
            raise ValueError("Request body must be smaller than 32 KB.")
        if "application/json" not in self.headers.get("Content-Type", "").lower():
            raise ValueError("Content-Type must be application/json.")
        try:
            payload = json.loads(self.rfile.read(length))
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise ValueError("Request body must contain valid JSON.") from None
        if not isinstance(payload, dict):
            raise ValueError("Request body must be a JSON object.")
        return payload

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/api/health":
            self.send_json(200, {"ok": True, "database": "sqlite"})
            return

        relative_path = unquote(path.lstrip("/")) or "index.html"
        requested_file = (ROOT / relative_path).resolve()
        try:
            requested_file.relative_to(ROOT)
        except ValueError:
            self.send_error(404)
            return
        if not requested_file.is_file():
            self.send_error(404)
            return
        content_types = {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "text/javascript; charset=utf-8",
            ".json": "application/json; charset=utf-8",
            ".svg": "image/svg+xml",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
            ".ico": "image/x-icon",
        }
        content_type = content_types.get(requested_file.suffix.lower(), "application/octet-stream")
        body = requested_file.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header(
            "Cache-Control",
            "no-cache" if requested_file.suffix.lower() in (".html", ".json") else "public, max-age=86400",
        )
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        path = urlsplit(self.path).path
        if path not in ("/api/bookings", "/api/orders"):
            self.send_json(404, {"error": "API endpoint not found."})
            return
        try:
            payload = self.read_json()
            if path == "/api/bookings":
                booking = self.create_booking(payload)
                self.send_json(201, {"ok": True, "id": booking["id"], "token": booking["token"]})
                return
            else:
                record_id = self.create_order(payload)
        except ValueError as error:
            self.send_json(400, {"error": str(error)})
            return
        except sqlite3.Error:
            self.log_error("Database operation failed.")
            self.send_json(500, {"error": "We could not save your request. Please try again."})
            return
        self.send_json(201, {"ok": True, "id": record_id})

    def create_booking(self, payload):
        name = text_field(payload, "name", "Name", 100)
        phone = text_field(payload, "phone", "Phone number", 30)
        validate_phone(phone)
        request_type = text_field(payload, "type", "Request type", 40)
        if request_type not in ("table", "cake"):
            raise ValueError("Choose a valid reservation or cake inquiry type.")
        request_type = "Café Table Reservation" if request_type == "table" else "Custom Cake Order"
        requested_date = text_field(payload, "date", "Date", 10)
        try:
            parsed_date = date.fromisoformat(requested_date)
        except ValueError:
            raise ValueError("Choose a valid date.") from None
        if parsed_date < date.today():
            raise ValueError("The requested date cannot be in the past.")
        size = text_field(payload, "size", "Party size or cake size", 60)
        preferred_time = text_field(payload, "time", "Preferred time", 60)
        notes = text_field(payload, "notes", "Notes", 1000, required=False)
        with connect_database() as connection:
            cursor = connection.execute(
                """
                INSERT INTO bookings (
                    customer_name, phone, request_type, requested_date, size,
                    preferred_time, notes, created_at, confirmation_token
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    name,
                    phone,
                    request_type,
                    requested_date,
                    size,
                    preferred_time,
                    notes,
                    utc_timestamp(),
                    secrets.token_hex(8).upper(),
                ),
            )
            return {
                "id": cursor.lastrowid,
                "token": connection.execute(
                    "SELECT confirmation_token FROM bookings WHERE id = ?",
                    (cursor.lastrowid,),
                ).fetchone()["confirmation_token"],
            }

    def create_order(self, payload):
        name = text_field(payload, "name", "Name", 100)
        phone = text_field(payload, "phone", "Phone number", 30)
        validate_phone(phone)
        fulfillment = text_field(payload, "fulfillment", "Fulfillment method", 20)
        if fulfillment not in ("pickup", "delivery"):
            raise ValueError("Choose pickup or delivery.")
        address = text_field(payload, "address", "Delivery address", 300, required=fulfillment == "delivery")
        if fulfillment == "pickup":
            address = ""
        items = payload.get("items")
        if not isinstance(items, list) or not 1 <= len(items) <= 55:
            raise ValueError("Your order must contain between 1 and 55 items.")

        clean_items = []
        seen_ids = set()
        subtotal = 0
        for item in items:
            if not isinstance(item, dict):
                raise ValueError("Order items are invalid.")
            product_id = item.get("id")
            quantity = item.get("qty")
            price = item.get("price")
            product_name = item.get("name")
            if isinstance(product_id, bool) or not isinstance(product_id, int) or not 1 <= product_id <= 55:
                raise ValueError("An order item is invalid.")
            if product_id in seen_ids:
                raise ValueError("Combine duplicate products into one order item.")
            if isinstance(quantity, bool) or not isinstance(quantity, int) or not 1 <= quantity <= 99:
                raise ValueError("Item quantities must be between 1 and 99.")
            if isinstance(price, bool) or not isinstance(price, int) or not 1 <= price <= 1_000_000:
                raise ValueError("An order item price is invalid.")
            if not isinstance(product_name, str) or not product_name.strip() or len(product_name) > 200:
                raise ValueError("An order item name is invalid.")
            seen_ids.add(product_id)
            clean_items.append((product_id, product_name.strip(), quantity, price))
            subtotal += quantity * price
            if subtotal > 10_000_000:
                raise ValueError("Order total is above the supported limit.")

        tax = (subtotal * 5 + 50) // 100
        delivery_fee = 40 if fulfillment == "delivery" else 0
        total = subtotal + tax + delivery_fee
        with connect_database() as connection:
            cursor = connection.execute(
                """
                INSERT INTO orders (
                    customer_name, phone, fulfillment, address, subtotal, tax,
                    delivery_fee, total, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (name, phone, fulfillment, address, subtotal, tax, delivery_fee, total, utc_timestamp()),
            )
            order_id = cursor.lastrowid
            connection.executemany(
                """
                INSERT INTO order_items (order_id, product_id, product_name, quantity, unit_price)
                VALUES (?, ?, ?, ?, ?)
                """,
                [(order_id, product_id, product_name, quantity, price) for product_id, product_name, quantity, price in clean_items],
            )
            return order_id

    def log_message(self, format_string, *args):
        if self.path.startswith("/api/"):
            return
        super().log_message(format_string, *args)


def main():
    initialize_database()
    host = os.environ.get("BAKERY_HOST", "127.0.0.1")
    port = int(os.environ.get("BAKERY_PORT", "8000"))
    server = ThreadingHTTPServer((host, port), BakeryRequestHandler)
    print("Bakery demo running at http://{}:{}".format(host, port), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping bakery demo.", flush=True)
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
