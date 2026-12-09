# Arxitektura — Telegram-First Taxi Platform

Bu hujjat loyihaning texnik tuzilishini, qabul qilingan qarorlarni va hali sizning
tasdig'ingizni kutayotgan masalalarni tushuntiradi.

## 1. Mahsulotni tushunish

- Yo'lovchi ham, haydovchi ham **bitta Telegram bot** va **bitta Mini App** dan foydalanadi.
- Bot: ro'yxatdan o'tishga yordam (telefon raqamini ulashish), bildirishnomalar, Mini Appni ochish,
  buyurtmani chatning o'zida qabul qilish/rad etish tugmalari.
- Mini App: xarita, ro'yxatdan o'tish, taksi chaqirish, haydovchi rejimi, faol safar ekrani.
- Haydovchi tanlash: **ketma-ket, eng yaqin haydovchidan boshlab** (bir buyurtma bir vaqtda faqat bitta haydovchiga).
- Narx va to'lov yo'q — kelishuv yo'lovchi va haydovchi o'rtasida.

## 2. Tizim arxitekturasi

```
 Telegram mijoz (Android / iOS / Desktop)
   │  Bot chat ───────────────► Telegram Bot API ◄────────┐
   │  Mini App (HTML/JS, Leaflet)                          │ (aiogram 3: polling yoki webhook)
   │     │ HTTPS REST  /api/*                              │
   │     │ WebSocket   /api/ws                             │
   ▼     ▼                                                 │
 ┌──────────────────────── FastAPI ilova (bitta jarayon) ──┴───────────┐
 │ api/routes  (yupqa routerlar)                                       │
 │ services    (biznes mantiq: users, drivers, rides, ride_state)       │
 │ realtime    (WebSocket hub)        notifications (Telegram + WS)    │
 │ bot         (aiogram handlerlar)   workers/sweeper (fon jarayoni)   │
 └──────────────────────────────┬──────────────────────────────────────┘
                                ▼
                     PostgreSQL 16 + PostGIS  (yagona haqiqat manbai)
```

- **PostgreSQL + PostGIS** — barcha holatlar (haydovchi holati, joylashuv, safarlar, takliflar) shu yerda.
  5 km qidiruv `ST_DWithin` + GiST indeks bilan, masofa `ST_Distance` (geography, metrda).
- **Fon jarayoni (sweeper)** har 5 soniyada: heartbeat kelmagan haydovchilarni OFFLINE qiladi,
  muddati o'tgan takliflarni keyingi haydovchiga o'tkazadi, juda uzoq qidirilgan safarlarni EXPIRED qiladi.
  Bir nechta server bo'lsa, `pg_try_advisory_lock` orqali faqat bittasi ishlaydi.
- **Redis hozircha ishlatilmaydi.** Sabab: bitta jarayonli MVP uchun keraksiz murakkablik.
  Gorizontal kengaytirishda (bir nechta API nusxasi) WebSocket xabarlarini tarqatish uchun Redis Pub/Sub
  qo'shiladi — `realtime/hub.py` shunga tayyor qilib ajratilgan.

## 3. Repozitoriy tuzilishi

```
backend/
  app/
    core/          config, logging, xatolar, vaqt, token, Telegram initData tekshiruvi
    db/            SQLAlchemy engine va session
    models/        ORM modellari (users, driver_profiles, driver_locations, rides, ride_offers, ride_events)
    schemas/       Pydantic API sxemalari (DB modellardan alohida)
    services/      biznes mantiq (users, drivers, rides, ride_state, geo, media)
    api/           REST routerlar + dependency'lar
    realtime/      WebSocket endpoint va ulanishlar hubi
    notifications/ Telegram xabar matnlari va jo'natuvchi
    bot/           aiogram handlerlar
    workers/       sweeper (heartbeat timeout, taklif muddati)
    main.py        ilova yig'uvchi (create_app)
  alembic/         migratsiyalar
  tests/           avtomatik testlar (haqiqiy PostGIS bilan)
frontend/          Mini App (HTML + CSS + vanilla JS modullar, Leaflet)
docs/              hujjatlar
docker-compose.yml, .env.example
```

## 4. Mas'uliyatlar taqsimoti

| Qism | Vazifasi |
|---|---|
| **Backend** | initData tekshiruvi, token berish, profillar, haydovchi holati, heartbeat/timeout, 5 km qidiruv, ketma-ket matching, holat mashinasi, ruxsatlar, foto saqlash, WebSocket |
| **Mini App** | UI (o'zbekcha), GPS olish, heartbeat/joylashuv yuborish, xarita, buyurtma oqimi, ilova qayta ochilganda holatni serverdan tiklash |
| **Bot** | /start, Mini App tugmasi, telefon raqamni qabul qilish (`contact`), bildirishnomalar, chatda Qabul/Rad tugmalari |

## 5. Ma'lumotlar bazasi bog'lanishlari

```
users 1──0..1 driver_profiles 1──1 driver_locations
users 1──* rides (passenger_id)
driver_profiles 1──* rides (driver_id, null bo'lishi mumkin)
rides 1──* ride_offers *──1 driver_profiles
rides 1──* ride_events *──0..1 users (actor)
```

Muhim cheklovlar (ma'lumotlar yaxlitligini bazaning o'zi kafolatlaydi):
- `ride_offers`: bitta safar uchun bir vaqtda **faqat bitta** PENDING taklif (ketma-ketlik kafolati).
- `ride_offers`: bitta haydovchida bir vaqtda faqat bitta PENDING taklif.
- `ride_offers`: (ride_id, driver_id) unikal — bitta haydovchiga bir safar ikki marta taklif qilinmaydi.
- `rides`: bitta yo'lovchida bitta faol safar; bitta haydovchida bitta faol safar.
- Barcha vaqtlar `timestamptz` (UTC), interfeysda Toshkent vaqti.
- GPS tarixi saqlanmaydi — faqat oxirgi joylashuv (`driver_locations`).

## 6. GPS va heartbeat cheklovlari (texnik tushuntirish)

- Telegram Mini App — bu Telegram ichidagi veb-sahifa. Ilova yopilsa, orqa fonga o'tsa yoki telefon
  ekrani o'chsa, operatsion tizim JavaScriptni **to'xtatadi yoki sekinlashtiradi**. Shuning uchun fon rejimida
  GPS kuzatuvi **kafolatlanmaydi** — bu native ilovasiz hal qilib bo'lmaydigan cheklov.
- Yechim: tizim **faol ochiq ilova** atrofida qurilgan:
  1. "Ishni boshlash"dan oldin ogohlantirish: *oynani ochiq va faol holda saqlang*.
  2. GPS: Telegram `LocationManager` (Bot API 8.0+), bo'lmasa brauzer `navigator.geolocation`.
  3. Joylashuv har ~7 soniyada, heartbeat har 15 soniyada (WebSocket orqali, uzilsa REST).
  4. `visibilitychange` va Telegram `activated/deactivated` hodisalari: ilovaga qaytilganda darhol yangi GPS
     va heartbeat yuboriladi; server haydovchini allaqachon OFFLINE qilgan bo'lsa, qayta "Ishni boshlash" so'raladi.
  5. `enableClosingConfirmation` — haydovchi onlayn paytida oynani tasodifan yopib qo'ymaslik uchun.
- **Server hal qiluvchi**: 90 soniya heartbeat bo'lmasa — OFFLINE, joylashuv o'chiriladi, xaritadan va
  matchingdan chiqariladi. Qidiruv so'rovlari ham vaqt bo'yicha filtrlaydi, shuning uchun sweeper kechiksa ham
  eskirgan haydovchi hech qachon ko'rinmaydi.
- 45 soniya (sozlanadi) joylashuv yangilanmasa, lekin heartbeat kelsa — `LOCATION_STALE` (xaritada ko'rinmaydi).
- Desktop brauzerda ishlashi mobil fon rejimida ishlashini isbotlamaydi — haqiqiy Android/iOS qurilmalarda
  sinash kerak (README'da ro'yxat bor).

## 7. Tasdiqingizni kutayotgan qarorlar (vaqtinchalik qabul qilingan)

Hammasi `.env` orqali sozlanadi yoki kodda oson o'zgartiriladi.

| # | Masala | Hozirgi vaqtinchalik qaror |
|---|---|---|
| 1 | Haydovchi javob berish vaqti | 30 soniya (`OFFER_TIMEOUT_SECONDS`) |
| 2 | Qidiruvning umumiy muddati | 10 daqiqa, keyin `EXPIRED` (`RIDE_SEARCH_TIMEOUT_SECONDS`) |
| 3 | Joylashuv "eskirgan" chegarasi | 45 soniya (`LOCATION_STALE_AFTER_SECONDS`) |
| 4 | Haydovchini admin tasdiqlashi | O'chirilgan (`DRIVER_REQUIRE_APPROVAL=false`). Yoqilsa, `python -m app.cli approve-driver <telegram_id>` |
| 5 | Haydovchi safarni bekor qila oladimi | Ha, faqat ACCEPTED/ARRIVED holatida (masalan yo'lovchi chiqmasa) — aks holda haydovchi BUSY holatda qolib ketadi |
| 6 | Taklifda yo'lovchi haqida nima ko'rinadi | Faqat ism; familiya va telefon — qabul qilgandan keyin |
| 7 | Faol safarda haydovchi aloqasi uzilsa | Safar bekor qilinmaydi, BUSY qoladi; yo'lovchiga "joylashuv yangilanmayapti" ko'rsatiladi |
| 8 | Telefon raqam | Telegram orqali ulashilgani `tasdiqlangan`; qo'lda kiritilgani ham qabul qilinadi (`+998XXXXXXXXX`) |
| 9 | Xarita plitkalari | Dev uchun OpenStreetMap; production uchun kalitli provayder (MapTiler/Stadia yoki o'z serveringiz) — `MAP_TILE_URL` |
| 10 | Manzil qidirish (geocoding) | Hozircha yo'q — manzil faqat xaritada belgilanadi |
| 11 | Bir foydalanuvchi ikki rolda | Bitta joriy rol; yo'lovchi profilini haydovchiga o'tkazish mumkin (va aksincha, OFFLINE bo'lsa) |
| 12 | Bekor qilish sabablari | Erkin matn (ixtiyoriy), tayyor ro'yxat yo'q |

## 8. Bosqichma-bosqich reja va holat

| Bosqich | Holat |
|---|---|
| 0 — Reja va arxitektura | ✅ shu hujjat |
| 1 — Asos (struktura, PostGIS, config, Docker, Alembic) | ✅ |
| 2 — Auth va profillar | ✅ |
| 3 — Mini App interfeysi | ✅ |
| 4 — GPS, heartbeat, WebSocket, yaqin haydovchilar | ✅ |
| 5 — Ketma-ket matching, atomik qabul | ✅ |
| 6 — Faol safar, jonli masofa, bildirishnomalar | ✅ |
| 7 — Testlar, deploy hujjati | ✅ avtomatik testlar; haqiqiy qurilmada sinov — sizning qadamingiz |
