# Bek Taxi — Telegram-First Taxi Platform

<p align="center"><img src="brand/bek-taxi-horizontal.png" alt="Bek Taxi" width="480"></p>

A taxi-hailing platform that runs entirely inside Telegram: a bot plus a Telegram Mini App.
Passengers see free drivers within 5 km on a map and request a ride. The system offers the ride to the
nearest drivers one at a time, and the first one to accept gets it. After that, both sides see the
live straight-line distance between them. There are no payments and no fare calculation: the price is
agreed between passenger and driver.

Architecture, data model, GPS limitations and open design decisions are described in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Tech stack

| Layer | Technology |
|---|---|
| Backend | Python 3.12, FastAPI, SQLAlchemy 2 (async), Alembic |
| Database | PostgreSQL 16 + PostGIS (geography, GiST index) |
| Bot | aiogram 3 (polling or webhook) |
| Mini App | Plain HTML / CSS / JavaScript (no build step), Leaflet maps |
| Realtime | WebSocket (`/api/ws`) with REST fallback |

## Project layout

```
backend/            FastAPI app, bot, migrations, tests
  app/api/          REST routes
  app/services/     business logic (matching, state machine, availability, admin stats)
  app/bot/          Telegram bot handlers
  app/realtime/     WebSocket hub
  app/workers/      background sweeper (offline drivers, expired offers)
  alembic/          migrations
  tests/            pytest suite (runs against real PostGIS)
frontend/           Mini App (index.html, css, js)
deploy/             single-VPS production setup (Docker Compose + Caddy)
brand/              logo and banner assets
docker/             database init scripts
docs/               architecture document
```

---

## 1. Requirements

- Docker Desktop (for PostgreSQL + PostGIS, and optionally for the app itself)
- [uv](https://docs.astral.sh/uv/) (Python package manager) to run the backend locally
- A Telegram account and [@BotFather](https://t.me/BotFather)
- A public **HTTPS** URL for testing on a phone (Telegram Mini Apps only open over HTTPS)

## 2. Create the Telegram bot

1. @BotFather → `/newbot` → choose a name and username → copy the **token**.
2. The token is a secret. Put it only in `.env` and never commit it.
3. The bot sets the Mini App menu button itself on startup (from `WEBAPP_URL`). You can also set it
   manually: @BotFather → `/mybots` → your bot → *Bot Settings* → *Menu Button*.

## 3. Run locally (development)

```bash
cp .env.example .env
```

Fill in at least:

```
JWT_SECRET=<long random string>
BOT_TOKEN=<BotFather token>
WEBAPP_URL=https://<your-tunnel-host>/
BOT_MODE=polling
```

Generate `JWT_SECRET`:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

Start the database (PostGIS on `localhost:55432`):

```bash
docker compose up -d db
```

Install dependencies, run migrations and start the server:

```bash
cd backend && uv sync && uv run alembic upgrade head
```

```bash
cd backend && uv run uvicorn app.main:create_app --factory --reload --port 8000
```

The app is served at `http://localhost:8000` (the Mini App frontend is served by the same server).

### HTTPS tunnel (testing on a phone)

Telegram Mini Apps require an `https://` URL. Expose the local server with a tunnel, for example:

```bash
cloudflared tunnel --url http://localhost:8000
```

or `ngrok http 8000`. Put the resulting `https://...` URL into `WEBAPP_URL` in `.env` and restart the
server. Then send `/start` to the bot — the **🚕 Taxi** button opens the Mini App.

### Testing in a browser without Telegram

Set `DEV_AUTH_ENABLED=true` and `BOT_MODE=disabled` in `.env`. Opening `http://localhost:8000` in a
regular browser then shows a "Dev login" screen where you can sign in with any Telegram ID. Use two
browser windows (or one incognito) — one as a driver, one as a passenger — to test the full flow.
**This mode is automatically refused in production.**

## 4. Run everything with Docker

```bash
docker compose up -d --build
```

The `app` container applies migrations on startup (`alembic upgrade head`) and serves on port `8000`.
Driver photos are stored in the `media` volume.

## 5. Tests

Tests run against a real PostGIS database (`taxi_test`, created automatically by docker compose):

```bash
docker compose up -d db
```

```bash
cd backend && uv run pytest
```

Coverage includes: initData signature validation, auth, profile and phone, driver registration,
online/offline/heartbeat, 5 km search, sequential matching, concurrent accepts (atomicity),
decline/timeout/re-offer, the ride state machine, authorization (no access to other people's rides),
cancellation, WebSockets and admin commands.

## 6. Production deployment

### Ready-made option: a single VPS (`deploy/` folder)

`deploy/` contains everything for one server: PostGIS + app + Caddy (automatic HTTPS), firewall setup
and daily backups (`/var/backups/bektaxi`, kept for 14 days). Without buying a domain you can use
`<ip-with-dashes>.sslip.io`.

```bash
sudo bash deploy/setup-server.sh
```

Create `/opt/bektaxi/.env` from `deploy/env.production.example` (chmod 600), then:

```bash
sudo docker compose -f deploy/docker-compose.prod.yml --env-file .env up -d --build
```

On Oracle Cloud, also open TCP ports 80 and 443 in the VCN Security List.

### Manual setup

1. An HTTPS domain (e.g. `https://taxi.example.com/`) behind a reverse proxy (Caddy / Nginx) that
   forwards `Upgrade` headers for WebSockets (`/api/ws`).
2. `.env`:
   ```
   APP_ENV=production
   LOG_JSON=true
   BOT_MODE=webhook
   WEBAPP_URL=https://taxi.example.com/
   WEBHOOK_BASE_URL=https://taxi.example.com
   WEBHOOK_SECRET=<random string>
   DEV_AUTH_ENABLED=false
   DATABASE_URL=postgresql+asyncpg://<user>:<password>@<host>:5432/<db>
   MAP_TILE_URL=<tile provider URL with API key>
   ```
   With `APP_ENV=production` the app **refuses to start** with unsafe settings (empty `JWT_SECRET`,
   missing `BOT_TOKEN`, non-HTTPS `WEBAPP_URL`, dev auth enabled, etc.).
3. `docker compose up -d --build` (or run the image on your own infrastructure).
   The webhook is registered automatically at `/telegram/webhook`.
4. Set up regular database backups.

### Map tiles

The default `tile.openstreetmap.org` is for testing only — the OSM tile usage policy forbids heavy
traffic. In production, plug in a keyed provider such as MapTiler, Stadia or Thunderforest (or your own
tile server) via `MAP_TILE_URL` and `MAP_TILE_ATTRIBUTION`.

### Scaling

This version is designed to run as a **single** app process: WebSocket connections and rate limits
live in memory. Running multiple replicas requires Redis pub/sub and a Redis-backed rate limiter.
Correctness of matching and accepting is guaranteed by PostgreSQL locks and unique indexes, so it holds
across replicas as well.

## 7. Administration

### Bot statistics (admins only)

Set `ADMIN_TELEGRAM_IDS=<your telegram id>` in `.env` (comma-separated for several admins). Send
`/myid` to the bot to find your ID. Then, in the bot:

- `/stats` — users, drivers, today's rides
- `/users` or `/users 50` — most recently registered users
- `/export` — all users as a CSV (Excel-friendly) file

Non-admins get no reply to these commands.

### Read-only database access

In production the database listens only on the server's loopback (`127.0.0.1:5432`). Use TablePlus or
DBeaver with an **"over SSH"** connection and a read-only role (e.g. `viewer`).

### Driver approval

When driver approval is required (`DRIVER_REQUIRE_APPROVAL=true`):

```bash
cd backend && uv run python -m app.cli approve-driver <telegram_id>
```

```bash
cd backend && uv run python -m app.cli reject-driver <telegram_id>
```

Inside Docker: `docker compose exec app python -m app.cli approve-driver <telegram_id>`.

## 8. Real-device test checklist

Automated and browser tests pass, but GPS and Telegram WebView behaviour can only be fully verified on
real devices. Use at least one **Android** phone and one **iPhone**:

- [ ] Bot `/start` → share phone number → Mini App opens
- [ ] Location permission is requested; a clear message appears if it is denied
- [ ] Driver registers (car photo from camera / gallery)
- [ ] Driver taps "Start work" → warning dialog → online; passenger sees them as a green marker
- [ ] If the driver closes the Mini App or backgrounds Telegram, they disappear from the passenger map within ~90 s
- [ ] Requesting a ride → the driver gets the offer both in the Mini App and as a bot message
- [ ] An offer unanswered for 30 s moves on to the next driver
- [ ] Two drivers accepting at the same time → only one gets the ride
- [ ] After acceptance, the distance updates on both sides as the driver moves
- [ ] Arrived → Start trip → Complete; cancellation works on both sides
- [ ] The call button dials the phone number
- [ ] State is restored correctly after the screen locks or the connection drops and returns

**Important limitation:** Telegram Mini Apps cannot send GPS in the background. While working, the
driver must keep the Mini App open and active — the interface tells the driver this clearly. See
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), section 6.

## 9. Security

- The Telegram `initData` signature (HMAC-SHA256 derived from the bot token) and its age are verified
  on the server, which then issues a short-lived JWT.
- Every request is authorized: a passenger sees only their own rides, a driver sees only rides and
  offers assigned to them. A driver's photo is served only to its owner and to the assigned passenger.
- The nearby-drivers list exposes per-viewer temporary identifiers and rounded coordinates instead of
  real IDs and exact positions.
- Rate limiting (auth, nearby-driver search, ride creation); uploaded file types are checked by magic bytes.
- All secrets live only in environment variables; `.env` is in `.gitignore`.
