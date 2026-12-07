# Outbox trace

## Step 1

- **O'chirishdan oldin va keyin (`/stats`):** `HOTEL_EMAIL_SECONDS=10` bilan `R101` broniga `201 Created` qaytdi va `/stats` `notificationsAccepted: 1, notificationsCompleted: 0, notificationsQueued: 0` ko'rsatdi (worker yuborish jarayonida edi); `Stop-Process -Force` dan keyin va qayta ishga tushirgach `/stats` barcha hisoblagichlarda `0` ko'rsatdi, `GET /reservations/R101` esa `200 OK` qaytardi (`hotel-read-from: replica`, `Confirmed`).
- **Ma'lumotlar bazalarida nima bor:** `hotel.reservations` jadvalida `R101 | Maya | R7 | 2026-11-12 | 2026-11-14 | Confirmed` bor, `payments.accounts` jadvalida esa `maya@example.com | 260.00` (240.00 depozit yechildi).
- **Email yuborilishi kerakligini hali kim biladi:** Hech kim - tasdiq faqat o'chirilgan jarayon xotirasidagi navbatda edi, shuning uchun uni yuborish kerakligini eslab qoladigan jadval, log yoki jarayon qolmadi.

```text
# O'chirishdan oldin (HOTEL_EMAIL_SECONDS=10)
POST /reservations -> 201 Created {"id":"R101","status":"Confirmed","notificationFailed":false}
GET /stats -> {"searches":0,"databaseQueries":2,"cacheHits":0,"cacheMisses":0,"notificationsAccepted":1,"notificationsRejected":0,"notificationsCompleted":0,"notificationsQueued":0}

# Stop-Process -Force va qayta ishga tushirishdan keyin
GET /stats -> {"searches":0,"databaseQueries":0,"cacheHits":0,"cacheMisses":0,"notificationsAccepted":0,"notificationsRejected":0,"notificationsCompleted":0,"notificationsQueued":0}
GET /reservations/R101 -> 200 OK (hotel-read-from: replica) {"id":"R101","room":"R7","checkIn":"2026-11-12","checkOut":"2026-11-14","status":"Confirmed"}
```

## Step 2

### (a) Broker o'chiq bo'lsa ham outbox saqlanadi

Broker to'xtatilgan (`docker compose stop broker`), ilova ishlab turgan holatda `POST /reservations` (`docs/requests/maya-r7.json`) yuborildi. Bron 201 qaytardi va outbox yozuvi DB ga tushdi, lekin `sent = f` bo'lib qoldi (relay brokerga yetkazolmagan). Broker qayta yoqilgach (`docker compose start broker`) relay navbatdagi o'tishda yozuvni yubordi va `sent = t` qildi; email servisi bitta email yubordi.

```text
POST /reservations (maya-r7.json, broker o'chiq) -> 201 Created
{"id":"R101","status":"Confirmed","notificationFailed":false}

# broker o'chiq paytda
SELECT id, event, reservation_id, sent FROM outbox ORDER BY id;
  id  |      event       | reservation_id | sent 
------+------------------+----------------+------
 9001 | BookingConfirmed | R101           | f
(1 row)

# broker qayta yoqilgandan keyin
SELECT id, reservation_id, sent FROM outbox ORDER BY id;
  id  | reservation_id | sent 
------+----------------+------
 9001 | R101           | t
(1 row)

SELECT note_id, reservation_id FROM emails ORDER BY note_id;
 note_id | reservation_id 
---------+----------------
    9001 | R101
(1 row)

# ilova logi
Email for R101 sent (note 9001).
```

### (b) Relay publish qilib, mark qilishdan oldin yiqilsa

`HOTEL_CRASH_BEFORE_MARK=1` bilan ilova ishga tushirildi va `docs/requests/nora-r7.json` yuborildi. Bron 201 qaytdi, relay brokerga publish qildi, lekin `outbox.sent` ni yozishdan oldin jarayon to'xtadi. Broker streamida 9002 notasi bor edi, outboxda esa `sent = f` edi. Ilova odatdagidek qayta ishga tushgach, relay o'sha yozuvni yana publish qildi (streamda 9002 ikki marta ko'rindi), email servisi esa ikkinchi nusxani tanib, bitta email yubordi.

```text
POST /reservations (nora-r7.json, HOTEL_CRASH_BEFORE_MARK=1) -> 201 Created
{"id":"R101","status":"Confirmed","notificationFailed":false}

# ilova logi (crash)
INFO:     ::1:63250 - "POST /reservations HTTP/1.1" 201 Created
HOTEL_CRASH_BEFORE_MARK: note 9001 is published and not marked sent - stopping now.

# crash paytida
SELECT id, reservation_id, sent FROM outbox ORDER BY id;
  id  | reservation_id | sent 
------+----------------+------
 9001 | R101           | f
(1 row)

XRANGE notes - +  (broker)
1796635900451-0
note
9001
event
BookingConfirmed
reservation
R101
payload
{"room": "R7", "checkIn": "2026-11-14", "checkOut": "2026-11-16", "guestEmail": "nora@example.com", "reservationId": "R101"}

# odatdagi qayta ishga tushirishdan keyin
SELECT id, reservation_id, sent FROM outbox ORDER BY id;
  id  | reservation_id | sent 
------+----------------+------
 9001 | R101           | t
(1 row)

SELECT note_id, reservation_id FROM emails ORDER BY note_id;
 note_id | reservation_id 
---------+----------------
    9001 | R101
(1 row)

XRANGE notes - +  (broker, 9002 ikki marta)
1796635900451-0
note
9001
...
1796635926075-0
note
9001
...
(same note id 9001, two stream entries)

# ilova logi (restart)
Email for R101 sent (note 9001).
Note 9001 again: already handled, no second email.
```

Xulosa: outbox yozuvi bron bilan bitta tranzaksiyada commit bo'ladi; relay "publish first, mark second" qiladi, shuning uchun yo'qolish o'rniga kamida bir marta yetkazish bo'ladi; email servisi `emails.note_id` bo'yicha idempotent bo'lgani uchun dublikat yetkazma bitta emailga tushadi.
