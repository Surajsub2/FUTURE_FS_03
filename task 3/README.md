# The Oven & Bean — Bakery Website Demo

A responsive bakery storefront concept with a Python standard-library server and a persistent SQLite database for table/cake requests and order inquiries.

## Run locally

Requires Python 3.9 or later; there are no third-party packages.

```powershell
python server.py
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). The server creates `data/orders.sqlite3` on first run. Set `BAKERY_DB_PATH` to use a different SQLite file, or `BAKERY_PORT` to choose another port.

The API is served by the same origin:

- `POST /api/bookings` saves table reservations and custom cake inquiries.
- `POST /api/orders` saves pickup/delivery order inquiries and item snapshots.
- `GET /api/health` reports whether the application server is reachable.

Each saved booking or cake inquiry receives a unique reference token. The confirmation summary displays the token and submitted details and can be printed; customers can share the token with the business when asking about their request. Existing SQLite databases are upgraded on startup to add tokens to older bookings.

These are inquiries, not paid orders or confirmed reservations; the business must contact customers to confirm details. For deployment, use a Python host with persistent disk storage for SQLite, or move the database to a managed database service. Do not expose this demo database or collect real customer information until the business has approved its privacy, retention, and security practices.

## Production checklist

1. Replace every illustrative business detail with owner-approved facts.
2. Add verified phone, WhatsApp, address, opening hours, menu, and photography.
3. Replace the placeholder service rating and customer reviews only with verified reviews.
4. Use a real live URL and add its canonical/Open Graph URL before publishing.
5. Connect `window.dataLayer` events to Google Analytics or a privacy-conscious analytics provider.
6. Protect access to SQLite, configure HTTPS, and add backup and retention policies.
7. Run a final mobile, keyboard, form, and Lighthouse pass on the production host.

## Deployment options

### Render or Railway

Deploy this repository as a Python web service. Set the start command to `python server.py`, set `BAKERY_HOST=0.0.0.0`, and attach persistent disk storage for `data/orders.sqlite3`.

### Render with a custom database path

Set `BAKERY_DB_PATH=/opt/render/project/src/data/orders.sqlite3` and ensure that directory is included in persistent disk storage.

### Static hosting

GitHub Pages, Netlify, and Vercel can host the interface, but table and order submissions require a separate deployed API service. Keep the existing Python server for full demo functionality.

## Before presenting to a business

This is a fictional student demo concept. Verify the business name, address, phone number, opening hours, menu, ratings, testimonials, and all other claims with the real owner; replace illustrative content before publishing.
