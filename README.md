# Mehmonxona bron qilish · ASDA kurs loyihasi (23-309 SW)

[English](README.en.md) · **O'zbekcha**

Advanced Software Design & Architecture amaliyotlari davomida qurilayotgan mehmonxona bron qilish ilovasi.
Hozirgi holat: **P12b**. Bu to'rtta moduldan (Rooms, Reservations, Payments, Notifications) iborat
modular monolith. Ilova http://localhost:5080 dagi HTTP API orqali ishlaydi, xonalar va bronlar
PostgreSQL'da saqlanadi, bron qoidasi esa PostgreSQL exclusion constraint bilan himoyalangan.
P08 dan beri bo'sh xonalar qidiruvi Redis keshidan o'qiydi (cache-aside, TTL 30 soniya), **GET /stats**
hisoblagichlarni ko'rsatadi, **tools/measure.py** qidiruvni o'lchaydi.
P10 dan beri tasdiqlash emaili so'rov ichida emas, cheklangan (bounded) fon navbatidan yuboriladi: bron
millisekundda javob beradi, navbat to'lsa email rad etiladi va sanaladi (bron baribir muvaffaqiyatli).
P11 dan beri bron ixtiyoriy **Idempotency-Key** sarlavhasini qabul qiladi: bir xil kalit bilan qayta
yuborilgan so'rov o'sha bronni qaytaradi (409 emas), boshqa so'rov uchun ishlatilgan kalit esa **422**
oladi; mijozlar **hotel_booking/api_retry.py** dagi backoff bilan qayta urinadi.
P12 dan beri o'qishlar replikaga boradi (read-your-writes oynasi bilan). P12b dan beri bron ikkinchi
PostgreSQL bazasidan (`payments`) bir kechaga 120 EUR depozit oladi va bron + depozit ikki fazali
commit (PREPARE/COMMIT PREPARED) bilan birga tasdiqlanadi yoki birga bekor qilinadi.

## Ishga tushirish

Python 3.10 yoki undan yangi versiya va Docker Desktop kerak.

```text
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt

docker compose up -d             # R7/R8 bilan hotel DB, replica, payments DB va Redis (init skriptlar faqat birinchi startda)
python main.py                   # http://localhost:5080 dagi API (shartnoma: /openapi.yaml)
python main.py --demo            # to'qqiz qatorli demo, ma'lumotlar ro'yxatlarda
python main.py --race            # ikki mehmon R7 ni bir vaqtda bron qiladi; faqat bittasi oladi

$env:HOTEL_PORT = "5081"         # ikkinchi instance (standart 5080)
$env:HOTEL_SLOW_STEP = "1"       # race oynasini kengaytiradi (standart 0)
$env:HOTEL_REDIS_PORT = "6379"   # Redis porti (standart 6379)
$env:HOTEL_PAYMENTS_PORT = "5434"# payments DB porti (standart 5434)
$env:HOTEL_EMAIL_SECONDS = "1"   # email yuboruvchini sekinlashtiradi (standart 0)
$env:HOTEL_QUEUE_CAPACITY = "10" # email navbatining sig'imi (standart 10)
$env:HOTEL_WORKERS = "1"         # fon ishchilar soni (standart 1)
$env:HOTEL_CRASH_BETWEEN_PHASES = "1" # 2PC: qaror yozilgach, commitdan oldin to'xtaydi (faqat tajriba)
python main.py
python tools/race_http.py http://localhost:5081   # DOUBLE BOOKED yoki CORRECT chiqaradi
python tools/measure.py          # 1000 ta qidiruv va GET /stats farqi (ilova ishlab turganda)
```

Tekshiruvlar: 36 ta test (xulq, API, navbat, idempotentlik, replica o'qishlari, depozit va 2PC) va `pyproject.toml` dagi uchta modul chegarasi.

```text
python -m unittest -v
lint-imports                     # kutilgan natija: Contracts: 3 kept, 0 broken.
```

Baza va keshni `docker compose down` bilan to'xtating (`-v` ni faqat bazadagi ma'lumotlarni o'chirmoqchi bo'lsangiz qo'shing). `db/init.sql` yoki `db/payments.sql` o'zgarganda `docker compose down -v && docker compose up -d --wait` kerak (init skriptlar faqat birinchi startda ishlaydi; bu buyruq mahalliy volume'larni o'chiradi).

## Tuzilishi

```text
hotel_booking/
├── rooms/           Room, RoomCatalog                | ichki: InMemory/PostgresRoomCatalog
├── reservations/    BookingService, bron qoidasi     | ichki: InMemory/PostgresReservationStore
├── payments/        PaymentStatus, PaymentService    | ichki: InMemory/PostgresPaymentService
├── notifications/   Confirmation, NotificationSender | ichki: Email/Sms yuboruvchilar
├── api.py           HTTP endpointlar, to'rtta moduldan tashqarida
├── api_commit.py    ikki fazali commit koordinatori (2PC), to'rtta moduldan tashqarida
├── api_retry.py     backoff, jitter va deadline bilan qayta urinish, to'rtta moduldan tashqarida
└── api_cache.py     Redisdagi qidiruv keshi, to'rtta moduldan tashqarida
main.py              wiring: ichki kodni nomlaydigan yagona ilova fayli
db/init.sql          rooms, reservations, idempotency_keys, decisions (hotel DB)
db/payments.sql      accounts va payments (payments DB)
tools/race_http.py   ishlab turgan ilovaga ikkita HTTP bron yuboradi (faqat Python standart kutubxonasi)
tools/measure.py     ishlab turgan ilovaga 1000 ta qidiruv yuboradi (faqat Python standart kutubxonasi)
tools/burst.py       30 ta bronni ketma-ket yuboradi va GET /stats ni o'qiydi (faqat Python standart kutubxonasi)
tools/commit_cost.py 2PC narxini o'lchaydi (faqat Python standart kutubxonasi + psycopg)
```

## Hujjatlar

| Fayl | Amaliyot |
|---|---|
| `docs/requirements.md` | P03: R1–R6 talablari, tekshiruvlari va isbot qatorlari |
| `docs/design-notes.md` | P03, P04, P06, P07, P08, P09, P10 va P11 bo'yicha qaydlar |
| `docs/diagrams.drawio` | Use cases, Classes, Sequence - book/cancel, Activity - book (P03); Classes - after (P04); Context map (P05); Modules (P06) |
| `docs/quality-scenarios.md` | P05: manfaatdor tomonlar va S1–S6 ssenariylari |
| `docs/contexts.md` | P05: so'zlar, to'rtta kontekst, qoida egalari, har bir chegaradan nima o'tadi |
| `docs/adr-001-modular-monolith.md` | P06: arxitektura qarori |
| `docs/capacity.md` | P07: sig'im (capacity) hisobi |
| `docs/openapi.yaml` | P07: API shartnomasi (uchta operatsiya, beshta xato nomi); P08 da GET /stats qo'shildi |
| `docs/api-check.md` | P07: PostgreSQL'ga yuborilgan yettita so'rov va restart tekshiruvi |
| `docs/cache-experiment.md` | P08: qidiruvni o'lchash, Redis kesh, eskirgan natija, invalidation, hot key |
| `docs/adr-002-cache-availability.md` | P08: qidiruvni Redisda keshlash qarori |
| `docs/interleaving.md` | P09: double booking interleaving, to'rtta o'lchangan yechim va psql tajribalari |
| `docs/queue-trace.md` | P10: emailning narxi, cheklanmagan va cheklangan navbat, to'xtatish |
| `docs/adr-004-notification-concurrency.md` | P10: tasdiqlash emailini cheklangan navbatdan yuborish qarori |
| `docs/adr-003-booking-concurrency.md` | P09: exclusion constraint haqidagi qaror |
| `docs/adr-005-idempotent-booking.md` | P11: xavfsiz qayta urinish (idempotent bron) qarori |
| `docs/adr-006-read-replica.md` | P12: read replica va read-your-writes qarori |
| `docs/replica-lag.md` | P12: replica lag o'lchovi |
| `docs/adr-007-two-phase-commit.md` | P12b: ikki bazani 2PC bilan commit qilish qarori |
| `docs/two-databases.md` | P12b: qo'lda 2PC izohi (birin-ketin, PREPARE, crash) |
| `docs/two-phase-cost.md` | P12b: 2PC narxi (median/p95) |
| `docs/himoya-izohlari.md` | Individual himoya uchun o'zbekcha izohlar |



