# Telegram-First Taxi Platform

Telegram bot + Telegram Mini App orqali ishlaydigan taksi chaqirish platformasi.
Yo'lovchi 5 km atrofdagi bo'sh haydovchilarni xaritada ko'radi, taksi chaqiradi; tizim eng yaqin
haydovchiga ketma-ket taklif yuboradi, birinchi qabul qilgan haydovchi buyurtmani oladi va ikkala tomon
bir-birigacha bo'lgan jonli (to'g'ri chiziq bo'yicha) masofani ko'radi. To'lov va narx hisoblash yo'q —
narx yo'lovchi va haydovchi o'rtasida kelishiladi.

Arxitektura, ma'lumotlar bazasi, GPS cheklovlari va **sizning tasdiqingizni kutayotgan qarorlar** —
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Texnologiyalar

| Qatlam | Texnologiya |
|---|---|
| Backend | Python 3.12, FastAPI, SQLAlchemy 2 (async), Alembic |
| Ma'lumotlar bazasi | PostgreSQL 16 + PostGIS (geography, GiST indeks) |
| Bot | aiogram 3 (polling yoki webhook) |
| Mini App | HTML / CSS / JavaScript (build shart emas), Leaflet xarita |
| Real vaqt | WebSocket (`/api/ws`) + REST zaxira |

## Tuzilma

```
backend/            FastAPI ilova, bot, migratsiyalar, testlar
  app/api/          REST yo'llari
  app/services/     biznes mantiq (matching, holatlar mashinasi, mavjudlik)
  app/bot/          Telegram bot handlerlari
  app/realtime/     WebSocket hub
  app/workers/      fon "sweeper" (offline, muddati o'tgan takliflar)
  alembic/          migratsiyalar
  tests/            pytest testlari (haqiqiy PostGIS bilan)
frontend/           Mini App (index.html, css, js)
docker/             DB init skriptlari
docs/               arxitektura hujjati
```

---

## 1. Talablar

- Docker Desktop (PostgreSQL+PostGIS uchun, ixtiyoriy ravishda ilovaning o'zi uchun ham)
- [uv](https://docs.astral.sh/uv/) (Python paket menejeri) — backendni lokal ishlatish uchun
- Telegram hisob va [@BotFather](https://t.me/BotFather)
- Telefon sinovi uchun ochiq **HTTPS** manzil (Telegram Mini App faqat HTTPS bilan ochiladi)

## 2. Telegram botni yaratish

1. @BotFather → `/newbot` → nom va username bering → **token**ni oling.
2. Token — maxfiy. Uni faqat `.env` fayliga yozing, hech qayerga commit qilmang.
3. Mini App menyu tugmasini bot o'zi ishga tushganda o'rnatadi (`WEBAPP_URL` asosida).
   Xohlasangiz @BotFather → `/mybots` → bot → *Bot Settings* → *Menu Button* orqali qo'lda ham qo'yish mumkin.

## 3. Lokal ishga tushirish (dasturchi rejimi)

```bash
cp .env.example .env
```

`.env` ichida kamida quyidagilarni to'ldiring:

```
JWT_SECRET=<uzun tasodifiy qator>
BOT_TOKEN=<BotFather token>
WEBAPP_URL=https://<sizning-tunnel-manzilingiz>/
BOT_MODE=polling
```

`JWT_SECRET` yaratish:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

Ma'lumotlar bazasini ishga tushiring (PostGIS, `localhost:55432`):

```bash
docker compose up -d db
```

Backend bog'liqliklari, migratsiyalar va server:

```bash
cd backend && uv sync && uv run alembic upgrade head
```

```bash
cd backend && uv run uvicorn app.main:create_app --factory --reload --port 8000
```

Ilova `http://localhost:8000` da ochiladi (Mini App frontendi ham shu server orqali beriladi).

### HTTPS tunnel (telefonda sinash uchun)

Telegram Mini App `https://` manzilni talab qiladi. Lokal server uchun tunnel ishlating, masalan:

```bash
cloudflared tunnel --url http://localhost:8000
```

yoki `ngrok http 8000`. Berilgan `https://...` manzilni `.env` dagi `WEBAPP_URL` ga yozing va serverni
qayta ishga tushiring. Keyin botga `/start` yuboring → **🚕 Taksi** tugmasi Mini Appni ochadi.

### Telegram'siz brauzerda sinash

`.env` da `DEV_AUTH_ENABLED=true` va `BOT_MODE=disabled` qo'ysangiz, oddiy brauzerda
`http://localhost:8000` ochilganda "Dev kirish" oynasi chiqadi — istalgan Telegram ID bilan kirasiz.
Ikki xil brauzer oynasida (yoki inkognito) bittasi haydovchi, bittasi yo'lovchi bo'lib to'liq oqimni
sinash mumkin. **Production'da bu rejim avtomatik taqiqlanadi.**

## 4. Docker bilan to'liq ishga tushirish

```bash
docker compose up -d --build
```

`app` konteyneri ishga tushganda migratsiyalarni avtomatik qo'llaydi (`alembic upgrade head`),
keyin `:8000` portda xizmat qiladi. Haydovchi rasmlari `media` volume'ida saqlanadi.

## 5. Testlar

Testlar haqiqiy PostGIS bazasida (`taxi_test`, docker compose avtomatik yaratadi) ishlaydi:

```bash
docker compose up -d db
```

```bash
cd backend && uv run pytest
```

Qamrov: initData imzosini tekshirish, auth, profil va telefon, haydovchi ro'yxatdan o'tishi,
online/offline/heartbeat, 5 km qidiruv, ketma-ket matching, bir vaqtdagi qabul (atomiklik),
rad etish/timeout/qayta yuborish, holatlar mashinasi, ruxsatlar (boshqa birovning safariga kira olmaslik),
bekor qilish, WebSocket.

## 6. Production deploy

### Tayyor variant: bitta VPS (`deploy/` papkasi)

`deploy/` ichida bitta server uchun hammasi tayyor: PostGIS + ilova + Caddy (avtomatik HTTPS),
firewall, kunlik zaxira (`/var/backups/bektaxi`, 14 kun). Domen sotib olmasdan
`<ip-chiziqcha-bilan>.sslip.io` manzilidan foydalanish mumkin.

```bash
sudo bash deploy/setup-server.sh
```

`deploy/env.production.example` asosida `/opt/bektaxi/.env` yarating (chmod 600), so'ng:

```bash
sudo docker compose -f deploy/docker-compose.prod.yml --env-file .env up -d --build
```

Oracle Cloud'da qo'shimcha: VCN Security List'da 80 va 443 TCP portlarini oching.

### Qo'lda sozlash

1. HTTPS domen (masalan `https://taxi.example.uz/`) va reverse proxy (Caddy / Nginx) — WebSocket
   (`/api/ws`) uchun `Upgrade` sarlavhalarini o'tkazishni yoqing.
2. `.env`:
   ```
   APP_ENV=production
   LOG_JSON=true
   BOT_MODE=webhook
   WEBAPP_URL=https://taxi.example.uz/
   WEBHOOK_BASE_URL=https://taxi.example.uz
   WEBHOOK_SECRET=<tasodifiy qator>
   DEV_AUTH_ENABLED=false
   DATABASE_URL=postgresql+asyncpg://<user>:<parol>@<host>:5432/<db>
   MAP_TILE_URL=<kalitli xarita provayderi URL>
   ```
   `APP_ENV=production` da ilova xavfsiz bo'lmagan sozlamalar bilan **ishga tushmaydi**
   (bo'sh `JWT_SECRET`, `BOT_TOKEN` yo'q, `WEBAPP_URL` HTTPS emas, dev auth yoqilgan va h.k.).
3. `docker compose up -d --build` (yoki image'ni o'z serveringizda ishga tushiring).
   Webhook `/telegram/webhook` manziliga avtomatik o'rnatiladi.
4. Bazaning muntazam zaxira nusxasini (backup) sozlang.

### Xarita tayllari

Standart `tile.openstreetmap.org` faqat sinov uchun — OSM siyosati katta trafikni taqiqlaydi.
Production uchun MapTiler / Stadia / Thunderforest kabi kalitli provayder yoki o'z tayl serveringizni
`MAP_TILE_URL` va `MAP_TILE_ATTRIBUTION` orqali ulang.

### Masshtablash

Hozirgi versiya **bitta** ilova jarayonida ishlashga mo'ljallangan: WebSocket ulanishlari va
rate-limit xotirada saqlanadi. Bir nechta nusxaga (replica) o'tishda Redis pub/sub va Redis asosidagi
rate-limit qo'shish kerak. Matching va qabul qilishning to'g'riligi esa PostgreSQL qulflari va unikal
indekslar bilan ta'minlangan — bir nechta nusxada ham buzilmaydi.

## 7. Administrator buyruqlari

### Botdagi statistika (faqat admin uchun)

`.env` da `ADMIN_TELEGRAM_IDS=<sizning telegram id>` (bir nechta bo'lsa vergul bilan). O'z ID'ingizni
botga `/myid` yuborib bilasiz. Keyin botda:

- `/stats` — foydalanuvchilar, haydovchilar, bugungi buyurtmalar
- `/users` yoki `/users 50` — oxirgi ro'yxatdan o'tganlar
- `/export` — barcha foydalanuvchilar CSV (Excel) fayl sifatida

Admin bo'lmaganlar bu buyruqlarga javob olmaydi.

### Bazani ko'rish (faqat o'qish)

Production bazasi faqat serverning ichki manzilida (`127.0.0.1:5432`). Ko'rish uchun TablePlus yoki DBeaver'da
**"over SSH"** ulanishdan foydalaning; `viewer` foydalanuvchisi faqat o'qiy oladi.

### Haydovchini tasdiqlash

Haydovchini tasdiqlash talab qilinsa (`DRIVER_REQUIRE_APPROVAL=true`):

```bash
cd backend && uv run python -m app.cli approve-driver <telegram_id>
```

```bash
cd backend && uv run python -m app.cli reject-driver <telegram_id>
```

Docker ichida: `docker compose exec app python -m app.cli approve-driver <telegram_id>`.

## 8. Haqiqiy telefonlarda sinov ro'yxati

Avtomatik testlar va brauzer sinovi o'tgan, lekin GPS va Telegram WebView xatti-harakati faqat
haqiqiy qurilmada to'liq tekshiriladi. Kamida bitta **Android** va bitta **iPhone** bilan:

- [ ] Bot `/start` → telefon raqamni ulashish → Mini App ochiladi
- [ ] Joylashuv ruxsati so'raladi; rad etilsa tushunarli xabar chiqadi
- [ ] Haydovchi ro'yxatdan o'tadi (mashina rasmi kameradan / galereyadan yuklanadi)
- [ ] Haydovchi "Ishni boshlash" → ogohlantirish oynasi → liniyada; yo'lovchi uni yashil belgida ko'radi
- [ ] Haydovchi Mini Appni yopsa / Telegram'ni fonga o'tkazsa — ~90 soniyada yo'lovchi xaritasidan yo'qoladi
- [ ] Taksi chaqirish → haydovchiga ham Mini App ichida, ham bot xabari orqali taklif keladi
- [ ] Taklif 30 soniyada javobsiz qolsa — keyingi haydovchiga o'tadi
- [ ] Ikki haydovchi bir vaqtda qabul qilsa — faqat bittasi oladi
- [ ] Qabul qilingach ikkala tomonda masofa haydovchi harakatlanganda yangilanadi
- [ ] Yetib keldim → Safarni boshlash → Yakunlash; bekor qilish ikkala tomonda
- [ ] Qo'ng'iroq qilish tugmasi telefon raqamini teradi
- [ ] Ekran qulflanganda / internet uzilib qayta ulanganda holat to'g'ri tiklanadi

**Muhim cheklov:** Telegram Mini App fon rejimida GPS yubora olmaydi. Haydovchi ishlayotganda
Mini App oynasi ochiq va faol turishi kerak — interfeys buni haydovchiga aniq aytadi. Batafsil:
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), 6-bo'lim.

## 9. Xavfsizlik

- Telegram `initData` imzosi (HMAC-SHA256, bot token asosida) va muddati serverda tekshiriladi;
  keyin qisqa muddatli JWT beriladi.
- Har bir so'rovda ruxsat tekshiriladi: yo'lovchi faqat o'z safarini, haydovchi faqat o'ziga
  biriktirilgan safar/taklifni ko'radi. Haydovchi rasmi faqat egasi va unga biriktirilgan yo'lovchiga beriladi.
- Yaqin haydovchilar ro'yxatida haqiqiy ID va aniq koordinatalar o'rniga shaxsiylashtirilgan
  vaqtinchalik identifikator va yaxlitlangan nuqta beriladi.
- Rate-limit (auth, yaqin haydovchilarni qidirish, buyurtma yaratish), fayl turi magic-bytes bo'yicha tekshiriladi.
- Barcha maxfiy qiymatlar faqat muhit o'zgaruvchilarida; `.env` `.gitignore` da.
