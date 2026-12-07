P12c · An outbox, a saga, and a clash you can see

P12b made a booking and its deposit commit together on two databases you own. Today the money moves to a card company that will not do that - and you find out what happens to the confirmation email when the app dies.



Activity sheet (opens in a new tab)

Printable presentation (opens in a new tab)

Where we are

Your hotel-booking folder has the P12b project: the app on http://localhost:5080, the hotel database, its replica, the payments database and Redis in Docker, 34 green checks, a deposit of 120 EUR a night taken with two-phase commit, and seven ADRs in docs/.



Why that is a problem now

What the hotel needs	What the P12b app does

A confirmation email for every booking, even when the app dies at the wrong moment	Keeps the email in a queue in memory. Kill the app after the commit and the email is gone - and nothing knows it was owed. Step 1 shows it.

To take deposits through a card company: another company's system	Uses two-phase commit, which needs PREPARE TRANSACTION on both sides. A card company will never hold a transaction open for the hotel.

To keep working when one step of a booking is refused after another already happened	Rolls everything back, because both databases are its own. With a card company, a charge that went through cannot be rolled back - only refunded.

The front desk's tablet to keep working when the Wi-Fi drops	Has no way to tell an edit that is out of date from an edit made on another machine at the same moment.

Where one booking goes at the end of today

After P12c: one booking as three steps, and its email as a note that cannot be lost

1\. POSTmaya-r7.json

Maya's phone

books R7, 12-14Nov

App instance

the sagathe relay

Hotel database

reservations,saga\_runsoutbox

Card company

charges

Broker

stream: notes

Email service

emails

1\. Maya books R7 for 12-14 November: two nights at 120 EUR, a deposit of 240.



Back

Play

Next

Restart

Step 1 of 7

The app holds the room, the card company takes the deposit, the app confirms - three commits on two systems. The confirmation is a row in the last of them, and the relay and the broker carry it to the email service.

Explain this diagram step by step

Legend: what the lines and shapes mean

Read the diagram as text

Today's plan

Step	What you do	What it adds to the project folder

Step 1 · The confirmation that is never sent	Kill P12b's app right after a booking, and look for the email	docs/outbox-trace.md, part 1

Step 2 · The outbox and the relay	The note in the booking's own transaction, published first and marked second; an email service that skips what it has handled	the outbox and emails tables, four Notifications files, docs/outbox-trace.md part 2

Step 3 · The booking as a saga	Hold, charge, confirm - and let the room go when the card is declined	saga\_runs, Pending, the card company, the saga, docs/saga-trace.md

Step 4 · When a later step is refused	Kill the app after the charge; recover; a refund that is refused and lands in the in-tray	the recovery at start, the crash switch, docs/saga-trace.md part 2

Step 5 · One counter per machine	Three edits of a special request: accepted, refused, and a clash kept for the front desk	the version vector, the clashes table, docs/clash-report.md

Step 6 · The decision record	Which of the hotel's jobs are sagas, and which stay inside one database	docs/adr-008-sagas-and-one-database.md

How you work today

Work in pairs on one laptop, in the hotel-booking folder from P12b, in the same language as before. Swap who types at every new step.



You need Docker Desktop running, your editor, and three terminals in the hotel-booking folder: one for the app, one for psql, one for curl.exe and the tests. Docker downloads nothing new: the broker is the same redis:8 image as the cache.



If you missed P12b: download the P12b runnable code in your language from the P12b lesson page and start from that.



The broker, added to docker-compose.yml

A second Redis, kept apart from the cache: the cache may forget, the broker may not. appendfsync always makes Redis write every note to disk before it answers.



docker-compose.yml, after the cache service (and `broker-data:` under volumes)

Copy code

\# P12c: the message broker. A second Redis, kept apart from the cache: the cache may forget, the

&#x20; # broker may not. appendfsync always: a note is on disk before Redis says it has it.

&#x20; broker:

&#x20;   image: redis:8

&#x20;   command: redis-server --appendonly yes --appendfsync always

&#x20;   ports:

&#x20;     - "6380:6379"

&#x20;   healthcheck:

&#x20;     test: redis-cli ping

&#x20;     interval: 1s

&#x20;     retries: 30

&#x20;   volumes:

&#x20;     - broker-data:/data

Your turn · open your project and start the broker

Start Docker Desktop and wait until it says "Engine running".

Open your hotel-booking folder in your editor, and open three terminals in the same folder.

Add the broker service above to docker-compose.yml, and broker-data: under volumes:.

Run docker compose up -d --wait, then docker compose exec broker redis-cli ping: it answers PONG.

Run your P12b checks: 34 green (Python: 31 tests, then "Contracts: 3 kept").

Open docs/design-notes.md and add a new heading at the bottom: # P12c design notes

When you finish, you have: Docker running with a broker that answers PONG, your P12b project open with 34 green checks, three terminals, and a "P12c design notes" heading.


Step 1 · The confirmation that is never sent

Before changing anything, make the problem happen. P12b's app, a slow mail server, and the app killed the way a crash kills it.



What happens, in order

Step 1: the booking is committed, the email is in memory, and the app is killed

1\. POST maya-r7.json

Maya's phone

App instance

P12b, unchanged

Hotel database

You

Stop-Process

1\. Maya books R7. With HOTEL\_EMAIL\_SECONDS=10 the app's email sender takes ten seconds per email.



Back

Play

Next

Restart

Step 1 of 7

R101 is in the database and Maya's 240 is taken. The email was in a queue in the app's memory, and died with it. Nothing anywhere records that an email was owed.

Explain this diagram step by step

Legend: what the lines and shapes mean

Read the diagram as text

Where "an email is owed" lives in P12b

That is the lecture's dual write, on your own app: the booking is in a database, and the promise to tell Maya is only in a running program.



Moment	Where the fact is kept	Survives the app dying?

Before the commit	Nowhere yet	-

After the commit	In P10's queue: a list in the app's memory	No. The list dies with the process.

After the restart	Nowhere	There is nothing left to survive. The booking is there; the email is owed by nobody.

Completed example: what you see

The app was started with HOTEL\_EMAIL\_SECONDS=10, so the email takes ten seconds to send - long enough to kill the app in between.



curl.exe and PowerShell, from the hotel-booking folder

Copy output

curl.exe -i -X POST http://localhost:5080/reservations -H "Content-Type: application/json" --data "@docs/requests/maya-r7.json"

HTTP/1.1 201 Created



{"id":"R101","status":"Confirmed","notificationFailed":false}



curl.exe -s http://localhost:5080/stats

{"searches":0,"databaseQueries":3,"cacheHits":0,"cacheMisses":0,"notificationsAccepted":1,"notificationsRejected":0,"notificationsCompleted":0,"notificationsQueued":0}



Stop-Process -Id (Get-NetTCPConnection -LocalPort 5080 -State Listen).OwningProcess -Force



\# start the app again, normally - then:

curl.exe -s http://localhost:5080/stats

{"searches":0,"databaseQueries":0,"cacheHits":0,"cacheMisses":0,"notificationsAccepted":0,"notificationsRejected":0,"notificationsCompleted":0,"notificationsQueued":0}



curl.exe -i http://localhost:5080/reservations/R101

HTTP/1.1 200 OK

hotel-read-from: replica



{"id":"R101","room":"R7","checkIn":"2026-11-12","checkOut":"2026-11-14","status":"Confirmed"}

Completed example: what the databases hold

psql

Copy output

\-- the hotel database

SELECT id, guest\_name, room, check\_in, check\_out, status FROM reservations;

&#x20; id  | guest\_name | room |  check\_in  | check\_out  |  status

\------+------------+------+------------+------------+-----------

&#x20;R101 | Maya       | R7   | 2026-11-12 | 2026-11-14 | Confirmed

(1 row)



\-- the payments database

SELECT guest\_email, balance FROM accounts WHERE guest\_email = 'maya@example.com';

&#x20;  guest\_email    | balance

\------------------+---------

&#x20;maya@example.com |  260.00

(1 row)

How to start your app with a slow mail server

Terminal 1

Copy output

C#

Python

Java

Go

JavaScript

Dart

$env:HOTEL\_EMAIL\_SECONDS = "10"; python main.py

Your turn · lose an email

You change no code in this step.



Start the app with the slow mail server (the command above, for your language).

In Terminal 3, book: curl.exe -i -X POST http://localhost:5080/reservations -H "Content-Type: application/json" --data "@docs/requests/maya-r7.json". Write down the id: R101.

Within ten seconds: curl.exe -s http://localhost:5080/stats - accepted 1, completed 0.

Still within ten seconds, kill the app: Stop-Process -Id (Get-NetTCPConnection -LocalPort 5080 -State Listen).OwningProcess -Force.

Start the app normally. Read /stats again, then curl.exe -i http://localhost:5080/reservations/R101.

In Terminal 2, check the booking and Maya's money: docker compose exec db psql -U hotel -d hotel, then the payments database with docker compose exec payments psql -U hotel -d payments.

Create docs/outbox-trace.md with the heading ## Step 1 and three lines: what /stats said before and after the kill, what the databases hold, and what still knows that an email is owed.

When you finish, you have: Evidence that a committed booking can lose its email for good, written in docs/outbox-trace.md.


Step 2 · The outbox and the relay

Write the note "somebody must be told" in the booking's own transaction. A relay publishes it to the broker, and an email service records the id of every note it emails, so a note that arrives twice is emailed once - unless that record fails to commit after the email was sent (the service stops, or the database fails, in between).



The note, carried

Step 2: the note is a row in the booking's own transaction, and the relay carries it

1\. POST maya-r7.json

Maya's phone

App instance

the relay

Hotel database

Broker

stream: notes

Email service

1\. Maya books R7.



Back

Play

Next

Restart

Step 1 of 8

Note 9001 is written in the same commit as R101, so it cannot be lost on its own. The relay publishes it first and marks it sent second; the email service writes down every note it has handled.

Explain this diagram step by step

Legend: what the lines and shapes mean

Read the diagram as text

What Step 2 adds

Piece	What it does

outbox and emails tables	The outbox holds each note owed, in the booking's commit; emails holds every note the email service has acted on.

The outbox sender	Keeps the NotificationSender promise by writing a row - so BookingService does not change. Its failure now fails the booking.

The relay	A loop in the app: take the oldest unsent note, publish it, then mark it sent.

The broker file	Publish, read and acknowledge on the broker. The only file that knows the broker is Redis. Given whole.

The email service	A loop in the app: read notes, skip a note id it has handled, send, then acknowledge.

Completed example: the two tables, at the end of db/init.sql

db/init.sql

Copy SQL

CREATE TABLE outbox (

&#x20;   id             bigint      GENERATED ALWAYS AS IDENTITY (START WITH 9001) PRIMARY KEY,

&#x20;   event          text        NOT NULL,

&#x20;   reservation\_id text        NOT NULL,

&#x20;   payload        jsonb       NOT NULL,

&#x20;   sent           boolean     NOT NULL DEFAULT false,

&#x20;   created\_at     timestamptz NOT NULL DEFAULT now(),

&#x20;   UNIQUE (reservation\_id, event)

);



CREATE TABLE emails (

&#x20;   note\_id        bigint      PRIMARY KEY,

&#x20;   reservation\_id text        NOT NULL,

&#x20;   sent\_at        timestamptz NOT NULL DEFAULT now()

);

Completed example: the outbox sender

In the booking service's reserve method, delete the try block (try/except in Python, try/catch elsewhere) around the confirmation call, and keep the call: the note is part of the booking now, so a note that cannot be written must fail the booking. P10's rule - "a failed message must not undo the booking" - was right for a queue in memory and is wrong for a row in the same commit.



Then, in your wiring, give BookingService this sender on the request's own session instead of the queue.



Your notifications module: the outbox

Copy code

C#

Python

Java

Go

JavaScript

Dart

class OutboxNotificationSender:

&#x20;   """Keeps the NotificationSender promise by writing a row, not by sending anything.



&#x20;   It writes on the session it is given - the booking's own - so the note and the booking commit

&#x20;   together or not at all. There is no try/except here on purpose: a note that cannot be written

&#x20;   must fail the booking, or the booking would commit with nothing remembering that an email is owed.

&#x20;   """



&#x20;   def \_\_init\_\_(self, session: Session) -> None:

&#x20;       self.\_session = session



&#x20;   def send\_confirmation(self, confirmation: Confirmation) -> None:

&#x20;       payload = {"reservationId": confirmation.reservation\_id, "guestEmail": confirmation.guest\_email,

&#x20;                  "room": confirmation.room\_number, "checkIn": confirmation.check\_in.isoformat(),

&#x20;                  "checkOut": confirmation.check\_out.isoformat()}

&#x20;       self.\_session.execute(

&#x20;           text("INSERT INTO outbox (event, reservation\_id, payload) VALUES (:event, :id, CAST(:payload AS jsonb))"),

&#x20;           {"event": CONFIRMED\_EVENT, "id": confirmation.reservation\_id, "payload": json.dumps(payload)})

Completed example: the relay - publish first, then mark

Your relay

Copy code

C#

Python

Java

Go

JavaScript

Dart

def relay\_one(outbox: Outbox, broker: Publisher, before\_mark: Callable\[\[int], None]) -> bool:

&#x20;   """Publishes the oldest unsent note, then marks it sent. False when there was none.



&#x20;   The order is the whole point. Marking first and crashing would lose the note for ever;

&#x20;   publishing first and crashing only sends it twice - and the email service skips a note it has

&#x20;   already handled. before\_mark is where Step 2's crash switch stops the app.

&#x20;   """

&#x20;   note = outbox.lock\_next\_unsent()

&#x20;   if note is None:

&#x20;       return False

&#x20;   broker.publish(note)          # 1. tell the broker

&#x20;   before\_mark(note.id)

&#x20;   outbox.mark\_sent(note.id)     # 2. only then write down that it was told

&#x20;   return True



class PostgresOutbox:

&#x20;   """The relay's view of the outbox table for one pass: one transaction, one note."""



&#x20;   def \_\_init\_\_(self, session: Session) -> None:

&#x20;       self.\_session = session



&#x20;   def lock\_next\_unsent(self) -> Note | None:

&#x20;       # FOR UPDATE SKIP LOCKED: the row stays locked until this pass commits, and a second relay

&#x20;       # (a second app instance) skips it instead of publishing it at the same moment.

&#x20;       row = self.\_session.execute(text(

&#x20;           "SELECT id, event, reservation\_id, payload::text AS payload FROM outbox WHERE NOT sent"

&#x20;           " ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED")).first()

&#x20;       return None if row is None else Note(row.id, row.event, row.reservation\_id, row.payload)



&#x20;   def mark\_sent(self, note\_id: int) -> None:

&#x20;       self.\_session.execute(text("UPDATE outbox SET sent = true WHERE id = :id"), {"id": note\_id})



class OutboxRelay:

&#x20;   """Runs relay\_one every 200 ms on its own connection, for as long as the app runs.



&#x20;   A relay that stopped at its first error would be the lost email again, so an error is printed

&#x20;   and the next pass simply tries again.

&#x20;   """



&#x20;   def \_\_init\_\_(self, engine: Engine, broker: Publisher, before\_mark: Callable\[\[int], None]) -> None:

&#x20;       self.\_engine = engine

&#x20;       self.\_broker = broker

&#x20;       self.\_before\_mark = before\_mark

&#x20;       self.\_stopping = threading.Event()



&#x20;   def start(self) -> None:

&#x20;       threading.Thread(target=self.\_run, name="outbox-relay", daemon=True).start()



&#x20;   def stop(self) -> None:

&#x20;       self.\_stopping.set()



&#x20;   def pass\_once(self) -> bool:

&#x20;       with Session(self.\_engine) as session, session.begin():

&#x20;           return relay\_one(PostgresOutbox(session), self.\_broker, self.\_before\_mark)



&#x20;   def \_run(self) -> None:

&#x20;       failing = False

&#x20;       while not self.\_stopping.is\_set():

&#x20;           try:

&#x20;               published = self.pass\_once()

&#x20;           except Exception as error:

&#x20;               # Said once, not every second: the relay keeps trying quietly until it works again.

&#x20;               if not failing:

&#x20;                   print(f"Relay: {describe(error)} - trying again every second.", flush=True)

&#x20;               failing = True

&#x20;               reconnect\_quietly(self.\_broker)

&#x20;               self.\_stopping.wait(1)

&#x20;               continue

&#x20;           if failing:

&#x20;               print("Relay: publishing again.", flush=True)

&#x20;               failing = False

&#x20;           if not published:

&#x20;               self.\_stopping.wait(0.2)  # nothing to send; after a note, look again at once

Given: the broker file

Copy it whole from your language's runnable ZIP. It reads its own unacknowledged notes first, so a note handed over just before a crash is handed over again after it.



Your broker file

Copy code

C#

Python

Java

Go

JavaScript

Dart

"""P12c Step 2: the message broker - Redis Streams, on the broker service in docker-compose.yml.



A stream is a log with acknowledgements. Every note published stays in it; a reader is handed the

notes it has not been handed yet; and a note handed over but never acknowledged is handed back when

the same reader asks again from the start - which is what saves an email whose reader was killed.

"""

from \_\_future\_\_ import annotations



from dataclasses import dataclass

from typing import Callable



from redis import Redis

from redis.exceptions import ResponseError



from hotel\_booking.notifications.outbox import Note



STREAM = "notes"

GROUP = "email"     # one group per kind of reader; today the email service is the only one

CONSUMER = "hotel"  # a fixed name: after a restart this reader is handed back what it never acknowledged





@dataclass(frozen=True)

class Delivery:

&#x20;   """One note as the broker handed it over. entry\_id is the broker's id for this copy: a note

&#x20;   published twice is two entries carrying the same note id."""

&#x20;   entry\_id: str

&#x20;   note: Note





class RedisStreamBroker:

&#x20;   """Publish, read and acknowledge, and nothing else: the only file that knows the broker is Redis."""



&#x20;   def \_\_init\_\_(self, connect: Callable\[\[], Redis]) -> None:

&#x20;       self.\_connect = connect

&#x20;       self.\_redis = connect()



&#x20;   def ensure\_group(self) -> None:

&#x20;       # From id 0, so notes published before the email service first started are read too.

&#x20;       # The group already existing is the normal case after the first start.

&#x20;       try:

&#x20;           self.\_redis.xgroup\_create(STREAM, GROUP, id="0", mkstream=True)

&#x20;       except ResponseError as error:

&#x20;           if "BUSYGROUP" not in str(error):

&#x20;               raise



&#x20;   def publish(self, note: Note) -> None:

&#x20;       # With appendfsync always, XADD answers only once the note is on the broker's disk.

&#x20;       self.\_redis.xadd(STREAM, {"note": str(note.id), "event": note.event, "reservation": note.reservation\_id,

&#x20;                                 "payload": note.payload})



&#x20;   def read(self) -> list\[Delivery]:

&#x20;       # This reader's own unacknowledged notes first (id 0), then new ones (">"). No BLOCK: the

&#x20;       # email service asks again every 200 ms, which every course language can do the same way.

&#x20;       for start in ("0", ">"):

&#x20;           answer = self.\_redis.xreadgroup(GROUP, CONSUMER, {STREAM: start}, count=10)

&#x20;           deliveries = \[Delivery(entry\_id, Note(int(fields\["note"]), fields\["event"], fields\["reservation"],

&#x20;                                                 fields\["payload"]))

&#x20;                         for \_, entries in answer for entry\_id, fields in entries if fields]

&#x20;           if deliveries:

&#x20;               return deliveries

&#x20;       return \[]



&#x20;   def acknowledge(self, delivery: Delivery) -> None:

&#x20;       self.\_redis.xack(STREAM, GROUP, delivery.entry\_id)



&#x20;   def reconnect(self) -> None:

&#x20;       """After any error: drop the connection and open a new one, so a broker that was restarted is

&#x20;       simply connected to afresh."""

&#x20;       try:

&#x20;           self.\_redis.close()

&#x20;       finally:

&#x20;           self.\_redis = self.\_connect()

Completed example: the email service

Your email service

Copy code

C#

Python

Java

Go

JavaScript

Dart

def handle(delivery: Delivery, emails: EmailLog, sender: NotificationSender) -> bool:

&#x20;   """Sends the note's email unless this note was handled before. True if an email went out.



&#x20;   The note id decides, not the broker's entry id: a note the relay published twice arrives as two

&#x20;   entries with one note id, and must still be one email.

&#x20;   """

&#x20;   note = delivery.note

&#x20;   if not emails.record(note.id, note.reservation\_id):

&#x20;       print(f"Note {note.id} again: already handled, no second email.", flush=True)

&#x20;       return False

&#x20;   sender.send\_confirmation(note.confirmation())

&#x20;   print(f"Email for {note.reservation\_id} sent (note {note.id}).", flush=True)

&#x20;   return True



class PostgresEmailLog:

&#x20;   """The emails table, on one transaction of the email service's own connection."""



&#x20;   def \_\_init\_\_(self, session: Session) -> None:

&#x20;       self.\_session = session



&#x20;   def record(self, note\_id: int, reservation\_id: str) -> bool:

&#x20;       # The primary key answers: a row comes back only if this note id was not there yet.

&#x20;       row = self.\_session.execute(

&#x20;           text("INSERT INTO emails (note\_id, reservation\_id) VALUES (:note, :reservation)"

&#x20;                " ON CONFLICT (note\_id) DO NOTHING RETURNING note\_id"),

&#x20;           {"note": note\_id, "reservation": reservation\_id}).first()

&#x20;       return row is not None



class EmailService:

&#x20;   """Reads the broker every 200 ms on its own connections, for as long as the app runs."""



&#x20;   def \_\_init\_\_(self, engine: Engine, broker: RedisStreamBroker, sender: NotificationSender) -> None:

&#x20;       self.\_engine = engine

&#x20;       self.\_broker = broker

&#x20;       self.\_sender = sender

&#x20;       self.\_stopping = threading.Event()



&#x20;   def start(self) -> None:

&#x20;       threading.Thread(target=self.\_run, name="email-service", daemon=True).start()



&#x20;   def stop(self) -> None:

&#x20;       self.\_stopping.set()



&#x20;   def pass\_once(self) -> int:

&#x20;       handled = 0

&#x20;       for delivery in self.\_broker.read():

&#x20;           with Session(self.\_engine) as session, session.begin():

&#x20;               handle(delivery, PostgresEmailLog(session), self.\_sender)

&#x20;           # Acknowledged only after the commit. Killed before this line, the note stays pending

&#x20;           # with the broker and is handed back after the restart - and the emails table, not the

&#x20;           # broker, decides whether that means a second email.

&#x20;           self.\_broker.acknowledge(delivery)

&#x20;           handled += 1

&#x20;       return handled



&#x20;   def \_run(self) -> None:

&#x20;       failing = False

&#x20;       ready = False

&#x20;       while not self.\_stopping.is\_set():

&#x20;           try:

&#x20;               if not ready:

&#x20;                   self.\_broker.ensure\_group()

&#x20;                   ready = True

&#x20;               handled = self.pass\_once()

&#x20;           except Exception as error:

&#x20;               if not failing:

&#x20;                   print(f"Email service: {describe(error)} - trying again every second.", flush=True)

&#x20;               failing = True

&#x20;               ready = False

&#x20;               reconnect\_quietly(self.\_broker)

&#x20;               self.\_stopping.wait(1)

&#x20;               continue

&#x20;           if failing:

&#x20;               print("Email service: reading again.", flush=True)

&#x20;               failing = False

&#x20;           if not handled:

&#x20;               self.\_stopping.wait(0.2)

Completed example: the wiring

Each loop has its own connections - one to the hotel database, one to the broker - so neither ever waits for a connection a request is holding.



Your wiring file

Copy code

C#

Python

Java

Go

JavaScript

Dart

\# P12c Step 2: the relay and the email service, each on its own connections - one to the hotel

\# database, one to the broker - so neither ever waits for a connection a request is holding.

def new\_broker() -> RedisStreamBroker:

&#x20;   # No retries inside the Redis client, and two-second timeouts: a broker that is down shows up

&#x20;   # in the relay's and the email service's own loops, which say so once and try every second.

&#x20;   port = int(os.getenv("HOTEL\_BROKER\_PORT", "6380"))

&#x20;   return RedisStreamBroker(lambda: Redis(host="localhost", port=port, decode\_responses=True,

&#x20;                                          retry=Retry(NoBackoff(), 0), socket\_connect\_timeout=2,

&#x20;                                          socket\_timeout=2))



def before\_mark(note\_id: int) -> None:

&#x20;   # Step 2: the relay dies after the broker has the note and before the outbox says so.

&#x20;   if os.getenv("HOTEL\_CRASH\_BEFORE\_MARK") == "1":

&#x20;       print(f"HOTEL\_CRASH\_BEFORE\_MARK: note {note\_id} is published and not marked sent - stopping now.",

&#x20;             flush=True)

&#x20;       os.\_exit(1)



relay = OutboxRelay(create\_engine(engine.url, pool\_size=1, max\_overflow=0, pool\_pre\_ping=True),

&#x20;                   new\_broker(), before\_mark)

emails = EmailService(create\_engine(engine.url, pool\_size=1, max\_overflow=0, pool\_pre\_ping=True),

&#x20;                     new\_broker(), email)

Completed example: the tests you write first

Your outbox tests

Copy code

C#

Python

Java

Go

JavaScript

Dart

class OutboxTests(unittest.TestCase):

&#x20;   def test\_the\_relay\_publishes\_a\_note\_before\_it\_marks\_it\_sent(self) -> None:

&#x20;       events: list\[str] = \[]

&#x20;       outbox, broker = ListOutbox(events), ListBroker(events)



&#x20;       self.assertTrue(relay\_one(outbox, broker, lambda note\_id: None))

&#x20;       self.assertFalse(relay\_one(outbox, broker, lambda note\_id: None), "nothing left to send")



&#x20;       self.assertEqual(\["publish 9001", "mark 9001"], events)



&#x20;   def test\_a\_relay\_that\_dies\_before\_marking\_publishes\_the\_note\_again(self) -> None:

&#x20;       events: list\[str] = \[]

&#x20;       outbox, broker = ListOutbox(events), ListBroker(events)



&#x20;       with self.assertRaises(Crash):

&#x20;           relay\_one(outbox, broker, crash)  # published, then the process dies

&#x20;       relay\_one(outbox, broker, lambda note\_id: None)  # the restarted relay finds it unsent



&#x20;       self.assertEqual(\[9001, 9001], broker.published, "at least once: the note went out twice")

&#x20;       self.assertEqual({9001}, outbox.sent)



&#x20;   def test\_a\_note\_handed\_over\_twice\_sends\_one\_email(self) -> None:

&#x20;       emails, sender = SetEmailLog(), CountingSender()

&#x20;       note = Note(9001, CONFIRMED\_EVENT, "R101", PAYLOAD)



&#x20;       first = handle(Delivery("1796038504950-0", note), emails, sender)

&#x20;       second = handle(Delivery("1796038505152-0", note), emails, sender)  # same note, a second entry



&#x20;       self.assertEqual((True, False), (first, second))

&#x20;       self.assertEqual(1, sender.sent)

Completed example: the broker stopped while Maya books

Terminals 2 and 3, and the app's terminal

Copy output

docker compose stop broker



curl.exe -i -X POST http://localhost:5080/reservations -H "Content-Type: application/json" --data "@docs/requests/maya-r7.json"

HTTP/1.1 201 Created



{"id":"R101","status":"Confirmed","notificationFailed":false}



\-- the hotel database

SELECT id, event, reservation\_id, sent FROM outbox;

&#x20; id  |      event       | reservation\_id | sent

\------+------------------+----------------+------

&#x20;9001 | BookingConfirmed | R101           | f

(1 row)



SELECT count(\*) AS emails FROM emails;

&#x20;emails

\--------

&#x20;     0

(1 row)



\# the app's terminal

Email service: the broker did not answer - trying again every second.

Relay: the broker did not answer - trying again every second.



docker compose start broker



\# the app's terminal, a second later

Email service: reading again.

Relay: publishing again.

Email for R101 sent (note 9001).



\-- the hotel database

SELECT id, event, reservation\_id, sent FROM outbox;

&#x20; id  |      event       | reservation\_id | sent

\------+------------------+----------------+------

&#x20;9001 | BookingConfirmed | R101           | t

(1 row)



SELECT note\_id, reservation\_id FROM emails;

&#x20;note\_id | reservation\_id

\---------+----------------

&#x20;   9001 | R101

(1 row)

The note published twice

Step 2: the relay dies after publishing and before marking, so note 9002 goes out twice

1\. XADD note 9002

App instance

the relay

Hotel database

9002

Broker

stream: notes

Email service

1\. The relay publishes note 9002, Nora's confirmation, and the broker keeps it.



Back

Play

Next

Restart

Step 1 of 8

The broker has the note and the outbox still says unsent, so the restarted relay publishes it again. The email service finds 9002 in its own record the second time, and sends nothing.

Explain this diagram step by step

Legend: what the lines and shapes mean

Read the diagram as text

Completed example: the relay killed before the mark

Terminals 2 and 3, and the app's terminal

Copy output

curl.exe -i -X POST http://localhost:5080/reservations -H "Content-Type: application/json" --data "@docs/requests/nora-r7.json"

HTTP/1.1 201 Created



{"id":"R102","status":"Confirmed","notificationFailed":false}



\# the app's terminal, its last line

HOTEL\_CRASH\_BEFORE\_MARK: note 9002 is published and not marked sent - stopping now.



\-- the hotel database

SELECT id, event, reservation\_id, sent FROM outbox ORDER BY id;

&#x20; id  |      event       | reservation\_id | sent

\------+------------------+----------------+------

&#x20;9001 | BookingConfirmed | R101           | t

&#x20;9002 | BookingConfirmed | R102           | f

(2 rows)



\# start the app again, normally - its terminal:

Email for R102 sent (note 9002).

Note 9002 again: already handled, no second email.



\-- the hotel database

SELECT id, sent FROM outbox ORDER BY id;

&#x20; id  | sent

\------+------

&#x20;9001 | t

&#x20;9002 | t

(2 rows)



SELECT note\_id, reservation\_id FROM emails ORDER BY note\_id;

&#x20;note\_id | reservation\_id

\---------+----------------

&#x20;   9001 | R101

&#x20;   9002 | R102

(2 rows)



docker compose exec broker redis-cli XLEN notes

(integer) 3



docker compose exec broker redis-cli XPENDING notes email

1\) (integer) 0

Completed example: docs/outbox-trace.md

docs/outbox-trace.md

Copy code

\# The confirmation that was owed



\## Step 1: P12b's app, killed after the commit



\- Maya booked R7, 12-14 November: 201, R101. /stats: accepted 1, completed 0 - the email was in the queue.

\- The app was killed by its process id. After the restart: R101 Confirmed, Maya 260.00, /stats all 0,

&#x20; and eleven seconds later still no email.

\- Nothing anywhere recorded that an email was owed: the queue lived only in the app's memory.



\## Step 2: the outbox



\- With the broker stopped, Maya's booking still answered 201. Note 9001 waited in the outbox (sent = f)

&#x20; and the relay said once that the broker did not answer. When the broker came back, the note was

&#x20; published, marked sent, and one email was sent.

\- With HOTEL\_CRASH\_BEFORE\_MARK=1 the app stopped after publishing note 9002 and before marking it. After

&#x20; the restart the relay published 9002 again: the stream has it twice (XLEN 3). The email service sent

&#x20; one email and skipped the second copy: "Note 9002 again: already handled".

\- Publish first, then mark: a crash can repeat a note, never lose it. The email service's table of

&#x20; handled notes is what makes the repeat harmless.

How to start your app with the crash switch

Terminal 1

Copy output

C#

Python

Java

Go

JavaScript

Dart

$env:HOTEL\_CRASH\_BEFORE\_MARK = "1"; python main.py



\# and afterwards, normally:

Remove-Item Env:HOTEL\_EMAIL\_SECONDS -ErrorAction SilentlyContinue; Remove-Item Env:HOTEL\_CRASH\_BEFORE\_MARK -ErrorAction SilentlyContinue; Remove-Item Env:HOTEL\_CRASH\_AFTER\_CHARGE -ErrorAction SilentlyContinue; python main.py

Your turn · build the outbox

Work in your own language: each test first, then the code that makes it pass.



Add the two tables to the end of db/init.sql. Recreate the databases so the scripts run: docker compose down -v, then docker compose up -d --wait.

Add the three outbox tests. Run your checks: they fail - there is no outbox yet.

Add the outbox sender, delete the try block around the confirmation call, copy in the broker file, and add the relay and the email service. Wire them as in the example. Run your checks: 37 green (Python: 34 tests, then "Contracts: 3 kept").

Start the app. docker compose stop broker, book docs/requests/maya-r7.json: 201, and the outbox row is unsent. docker compose start broker: one email, and the row is sent.

Stop the app. Start it with the crash switch and book docs/requests/nora-r7.json: the app stops after publishing note 9002.

Start it normally. Check the outbox, the emails table, and docker compose exec broker redis-cli XRANGE notes - +: note 9002 twice, one email.

Write what you saw under ## Step 2 in docs/outbox-trace.md.

When you finish, you have: A confirmation that survives the app dying, delivered at least once and recorded once, 37 green checks, and docs/outbox-trace.md.


Step 3 · The booking as a saga

The deposit goes to a card company now. It commits every charge at once and holds nothing open for the hotel - so a booking becomes three commits, and a refused step is made amends for, not rolled back.



Hold, charge, confirm

Step 3: hold, charge, confirm - three commits, and saga\_runs written with each

1\. POST maya-r7.json

Maya's phone

App instance

the saga

Hotel database

saga\_runs

Card company

1\. Maya books R7 for 12-14 November.



Back

Play

Next

Restart

Step 1 of 7

Each step commits on its own system at once. saga\_runs says how far R101 got, in the same hotel transaction as the step itself, so the saga can always be carried on from there.

Explain this diagram step by step

Legend: what the lines and shapes mean

Read the diagram as text

Two-phase commit and a saga, on the same booking

P12b: two-phase commit	P12c: a saga

When each system commits	Both at the end, after both promised	Each at once, one after another

What is held meanwhile	Locks on both databases	Only the room: the reservation is Pending

A later step is refused	Roll back both: nothing happened	Make amends: release the room, refund the money

Works with a card company?	No: it needs PREPARE TRANSACTION	Yes: two ordinary calls, each with a request id

Where the progress is	The decisions table	saga\_runs, written with every step

What Step 3 adds

Piece	What it does

The card company	charge and refund, each with a request id it answers from its own record. Given whole - in real life it is somebody else's code.

Pending, and the front desk	A reservation is born Pending and holds the room. The front desk says whether a room is in service, asked live.

hold, confirm, release	BookingService's three steps. The confirmation call moves into confirm.

The saga	Runs the steps in order and writes each one to saga\_runs, compare-and-set first.

Completed example: the tables

Recreate the databases so the scripts run: docker compose down -v, then docker compose up -d --wait.



db/init.sql and db/payments.sql

Copy SQL

\-- db/init.sql: the front desk's flag, Pending, and the saga's own record

CREATE TABLE rooms (number text PRIMARY KEY, type text NOT NULL,

&#x20;                   in\_service boolean NOT NULL DEFAULT true);

\--   in reservations:

&#x20;   status text NOT NULL CHECK (status IN ('Pending', 'Confirmed', 'Cancelled')),

&#x20;   ...

&#x20;   ) WHERE (status IN ('Pending', 'Confirmed'))      -- the overlap rule counts Pending too



CREATE TABLE saga\_runs (

&#x20;   reservation\_id text          PRIMARY KEY,

&#x20;   state          text          NOT NULL CHECK (state IN ('room\_reserved', 'charged', 'done',

&#x20;                                                          'compensating', 'compensated', 'stuck')),

&#x20;   guest\_email    text          NOT NULL,

&#x20;   amount         numeric(10,2) NOT NULL,

&#x20;   charge\_request text          NOT NULL,

&#x20;   refund\_request text,

&#x20;   outcome        text          CHECK (outcome IN ('Booked', 'DepositDeclined', 'RoomWithdrawn', 'DepositUnconfirmed')),

&#x20;   note           text,

&#x20;   updated\_at     timestamptz   NOT NULL DEFAULT now()

);



\-- db/payments.sql: the card company

\--   in accounts:   closed boolean NOT NULL DEFAULT false

CREATE TABLE charges (

&#x20;   request\_id     text          PRIMARY KEY,

&#x20;   reservation\_id text          NOT NULL,

&#x20;   guest\_email    text          NOT NULL,

&#x20;   kind           text          NOT NULL CHECK (kind IN ('charge', 'declined', 'refund', 'void')),

&#x20;   amount         numeric(10,2) NOT NULL CHECK (amount >= 0)

);

Given: the card company

Copy both files whole from your language's runnable ZIP. Read it for one idea: every call carries a request id, and the card company writes down what it decided for that id in the same transaction as the money. Asked again, it answers from that record.



Your payments module

Copy code

C#

Python

Java

Go

JavaScript

Dart

\# hotel\_booking/payments/\_\_init\_\_.py

"""Payments: the card company the hotel takes deposits through. Public contract: CardCompany, ChargeStatus

and RefundStatus.



P12c: the money is with a card company now - another company's system. It commits every charge and

refund at once and offers exactly two calls, each carrying a request id the hotel made. It will never

hold a transaction open for the hotel, so two-phase commit is off the table and the booking is a saga.

"""

from \_\_future\_\_ import annotations



from decimal import Decimal

from enum import Enum

from typing import Protocol





class ChargeStatus(Enum):

&#x20;   CHARGED = "Charged"

&#x20;   DECLINED = "Declined"

&#x20;   # The card company did not answer: nothing is known about the money.

&#x20;   UNAVAILABLE = "Unavailable"





class RefundStatus(Enum):

&#x20;   REFUNDED = "Refunded"

&#x20;   # The card company said no - the card is closed - and asking again will not change that.

&#x20;   REFUSED = "Refused"

&#x20;   UNAVAILABLE = "Unavailable"





class CardCompany(Protocol):

&#x20;   """A request id the card company has seen is answered from its own record and never acted on twice,

&#x20;   so the hotel may send the same call as often as it likes."""



&#x20;   def charge(self, request\_id: str, reservation\_id: str, guest\_email: str, amount: Decimal) -> ChargeStatus:

&#x20;       """Takes the amount from the guest's card. Declined: nothing was taken, and this request id will

&#x20;       always answer Declined."""

&#x20;       ...



&#x20;   def refund(self, request\_id: str, charge\_request: str, reservation\_id: str, guest\_email: str,

&#x20;              amount: Decimal) -> RefundStatus:

&#x20;       """Gives back what charge\_request took. A charge the card company never received is voided

&#x20;       instead, so it can never be taken later; that answers Refunded too - nothing is owed."""

&#x20;       ...



\# hotel\_booking/payments/internal.py

"""P12c: the card company - given to you whole, because in real life it is somebody else's code.



Read it for one idea: every call carries a request id, and the card company writes down what it decided

for that id in the same transaction as the money. Asked again, it answers from that record.

"""

from \_\_future\_\_ import annotations



import threading

from decimal import Decimal



from sqlalchemy import Engine, text

from sqlalchemy.exc import OperationalError



from hotel\_booking.payments import ChargeStatus, RefundStatus



\# SQLSTATE classes that mean the card company could not be reached: 08 connection exception,

\# 57 operator intervention (shutting down, starting up).

UNREACHABLE\_CLASSES = ("08", "57")



\# The guests' accounts, as db/payments.sql creates them.

STARTING\_BALANCES = {

&#x20;   "maya@example.com": Decimal(500),

&#x20;   "omar@example.com": Decimal(500),

&#x20;   "nora@example.com": Decimal(500),

&#x20;   "ali@example.com": Decimal(100),

}





class RefundRefused(Exception):

&#x20;   """Raised inside the refund's transaction to roll it back: the card cannot take the money."""





class InMemoryCardCompany:

&#x20;   """The card company in a dictionary, for the demo, the race and the tests. Same answers as

&#x20;   PostgresCardCompany: one decision per request id, a refund of nothing voids the charge id."""



&#x20;   def \_\_init\_\_(self, balances: dict\[str, Decimal], closed: set\[str] | None = None) -> None:

&#x20;       self.balances = dict(balances)

&#x20;       self.closed = set(closed or ())

&#x20;       self.charges: dict\[str, tuple\[str, Decimal]] = {}  # request id -> (kind, amount)

&#x20;       self.calls: list\[str] = \[]  # every call, in order: what a test reads

&#x20;       self.\_lock = threading.Lock()



&#x20;   def charge(self, request\_id: str, reservation\_id: str, guest\_email: str, amount: Decimal) -> ChargeStatus:

&#x20;       with self.\_lock:

&#x20;           self.calls.append(f"charge {request\_id}")

&#x20;           if request\_id in self.charges:

&#x20;               return ChargeStatus.CHARGED if self.charges\[request\_id]\[0] == "charge" else ChargeStatus.DECLINED

&#x20;           balance = self.balances.get(guest\_email)

&#x20;           if balance is None or balance < amount or guest\_email in self.closed:

&#x20;               self.charges\[request\_id] = ("declined", Decimal(0))

&#x20;               return ChargeStatus.DECLINED

&#x20;           self.balances\[guest\_email] = balance - amount

&#x20;           self.charges\[request\_id] = ("charge", amount)

&#x20;           return ChargeStatus.CHARGED



&#x20;   def refund(self, request\_id: str, charge\_request: str, reservation\_id: str, guest\_email: str,

&#x20;              amount: Decimal) -> RefundStatus:

&#x20;       with self.\_lock:

&#x20;           self.calls.append(f"refund {request\_id}")

&#x20;           if charge\_request not in self.charges:

&#x20;               self.charges\[charge\_request] = ("void", Decimal(0))

&#x20;               return RefundStatus.REFUNDED

&#x20;           if self.charges\[charge\_request]\[0] != "charge" or request\_id in self.charges:

&#x20;               return RefundStatus.REFUNDED

&#x20;           if guest\_email in self.closed:

&#x20;               return RefundStatus.REFUSED

&#x20;           self.balances\[guest\_email] += amount

&#x20;           self.charges\[request\_id] = ("refund", amount)

&#x20;           return RefundStatus.REFUNDED





class PostgresCardCompany:

&#x20;   """The card company's database (the payments service in docker-compose.yml). Every call is one

&#x20;   transaction on a connection of its own, committed before it answers - nothing waits for the hotel."""



&#x20;   def \_\_init\_\_(self, engine: Engine) -> None:

&#x20;       self.\_engine = engine



&#x20;   def charge(self, request\_id: str, reservation\_id: str, guest\_email: str, amount: Decimal) -> ChargeStatus:

&#x20;       try:

&#x20;           with self.\_engine.begin() as connection:

&#x20;               # 1. Claim the request id. Seen before: the answer is whatever was decided then.

&#x20;               claimed = connection.execute(text(

&#x20;                   "INSERT INTO charges (request\_id, reservation\_id, guest\_email, kind, amount)"

&#x20;                   " VALUES (:id, :reservation, :guest, 'charge', :amount)"

&#x20;                   " ON CONFLICT (request\_id) DO NOTHING RETURNING request\_id"),

&#x20;                   {"id": request\_id, "reservation": reservation\_id, "guest": guest\_email, "amount": amount}).first()

&#x20;               if claimed is None:

&#x20;                   kind = connection.execute(text("SELECT kind FROM charges WHERE request\_id = :id"),

&#x20;                                             {"id": request\_id}).scalar\_one()

&#x20;                   return ChargeStatus.CHARGED if kind == "charge" else ChargeStatus.DECLINED

&#x20;               # 2. Take the money - only from an open card with enough on it.

&#x20;               taken = connection.execute(text(

&#x20;                   "UPDATE accounts SET balance = balance - :amount"

&#x20;                   " WHERE guest\_email = :guest AND NOT closed AND balance >= :amount"),

&#x20;                   {"amount": amount, "guest": guest\_email}).rowcount

&#x20;               if taken == 0:

&#x20;                   # A decline is a decision too, kept under the same id: asked again, it stays Declined.

&#x20;                   connection.execute(text("UPDATE charges SET kind = 'declined', amount = 0 WHERE request\_id = :id"),

&#x20;                                      {"id": request\_id})

&#x20;                   return ChargeStatus.DECLINED

&#x20;               return ChargeStatus.CHARGED

&#x20;       except OperationalError as error:

&#x20;           if not unreachable(error):

&#x20;               raise

&#x20;           return ChargeStatus.UNAVAILABLE



&#x20;   def refund(self, request\_id: str, charge\_request: str, reservation\_id: str, guest\_email: str,

&#x20;              amount: Decimal) -> RefundStatus:

&#x20;       try:

&#x20;           return self.\_refund(request\_id, charge\_request, reservation\_id, guest\_email, amount)

&#x20;       except RefundRefused:

&#x20;           return RefundStatus.REFUSED  # rolled back: no refund row, so the hotel still owes this money

&#x20;       except OperationalError as error:

&#x20;           if not unreachable(error):

&#x20;               raise

&#x20;           return RefundStatus.UNAVAILABLE



&#x20;   def \_refund(self, request\_id: str, charge\_request: str, reservation\_id: str, guest\_email: str,

&#x20;               amount: Decimal) -> RefundStatus:

&#x20;       with self.\_engine.begin() as connection:

&#x20;           # 1. Void the charge id first. A row back means it was never charged - and now never

&#x20;           #    will be: a charge still on its way meets this row and answers Declined.

&#x20;           voided = connection.execute(text(

&#x20;               "INSERT INTO charges (request\_id, reservation\_id, guest\_email, kind, amount)"

&#x20;               " VALUES (:id, :reservation, :guest, 'void', 0)"

&#x20;               " ON CONFLICT (request\_id) DO NOTHING RETURNING request\_id"),

&#x20;               {"id": charge\_request, "reservation": reservation\_id, "guest": guest\_email}).first()

&#x20;           if voided is not None:

&#x20;               return RefundStatus.REFUNDED

&#x20;           kind = connection.execute(text("SELECT kind FROM charges WHERE request\_id = :id"),

&#x20;                                     {"id": charge\_request}).scalar\_one()

&#x20;           if kind != "charge":

&#x20;               return RefundStatus.REFUNDED  # declined or already voided: nothing was taken

&#x20;           # 2. Claim the refund's own id: seen before means it was already given back.

&#x20;           claimed = connection.execute(text(

&#x20;               "INSERT INTO charges (request\_id, reservation\_id, guest\_email, kind, amount)"

&#x20;               " VALUES (:id, :reservation, :guest, 'refund', :amount)"

&#x20;               " ON CONFLICT (request\_id) DO NOTHING RETURNING request\_id"),

&#x20;               {"id": request\_id, "reservation": reservation\_id, "guest": guest\_email, "amount": amount}).first()

&#x20;           if claimed is None:

&#x20;               return RefundStatus.REFUNDED

&#x20;           # 3. Give the money back - a closed card cannot take it.

&#x20;           given = connection.execute(text(

&#x20;               "UPDATE accounts SET balance = balance + :amount WHERE guest\_email = :guest AND NOT closed"),

&#x20;               {"amount": amount, "guest": guest\_email}).rowcount

&#x20;           if given == 0:

&#x20;               raise RefundRefused(request\_id)

&#x20;           return RefundStatus.REFUNDED





def unreachable(error: OperationalError) -> bool:

&#x20;   """A connection that never got an answer has no SQLSTATE; classes 08 and 57 are the server saying the

&#x20;   same. Anything else - a deadlock, say - is a real fault, and the request answers 500."""

&#x20;   state = getattr(error.orig, "sqlstate", None)

&#x20;   return state is None or state\[:2] in UNREACHABLE\_CLASSES

Completed example: Pending, and the front desk

Your reservations and rooms modules

Copy code

C#

Python

Java

Go

JavaScript

Dart

class ReservationStatus(Enum):

&#x20;   # P12c: held while the saga is still taking the deposit and asking the front desk. Not booked yet,

&#x20;   # but the room is held: nobody else can book those nights until it is Confirmed or Cancelled.

&#x20;   PENDING = "Pending"

&#x20;   CONFIRMED = "Confirmed"

&#x20;   CANCELLED = "Cancelled"





\# The statuses that hold a room. Pending is the semantic lock: the database does not know what it

\# means, so every query that asks "is this room free?" has to count it.

HOLDS\_THE\_ROOM = (ReservationStatus.PENDING, ReservationStatus.CONFIRMED)





class Reservation:

&#x20;   def \_\_init\_\_(self, reservation\_id: str, guest: Guest, room: Room, stay: DateRange,

&#x20;                status: ReservationStatus = ReservationStatus.PENDING) -> None:

&#x20;       self.id = reservation\_id

&#x20;       self.guest = guest

&#x20;       self.room = room

&#x20;       self.stay = stay

&#x20;       self.status = status

&#x20;       # P12c Step 5: what the guest asked for (None: nothing), and one counter per machine that changed it.

&#x20;       self.special\_request: str | None = None

&#x20;       self.version: dict\[str, int] = {}



&#x20;   # A reservation blocks a request when it holds the same room and shares a night.

&#x20;   def blocks(self, room: Room, stay: DateRange) -> bool:

&#x20;       return self.status in HOLDS\_THE\_ROOM and self.room == room and self.stay.overlaps(stay)



&#x20;   def confirm(self) -> bool:

&#x20;       """P12c: the saga's last step. Only a held reservation can be confirmed."""

&#x20;       if self.status != ReservationStatus.PENDING:

&#x20;           return False

&#x20;       self.status = ReservationStatus.CONFIRMED

&#x20;       return True



&#x20;   def release(self) -> bool:

&#x20;       """P12c: the saga decided "not booked", so the held room is let go."""

&#x20;       if self.status != ReservationStatus.PENDING:

&#x20;           return False

&#x20;       self.status = ReservationStatus.CANCELLED

&#x20;       return True



&#x20;   def cancel(self) -> bool:

&#x20;       """The guest's own cancel: only a Confirmed reservation."""

&#x20;       if self.status != ReservationStatus.CONFIRMED:

&#x20;           return False

&#x20;       self.status = ReservationStatus.CANCELLED

&#x20;       return True



class FrontDesk(Protocol):

&#x20;   """P12c: the front desk knows which rooms are out of service today - a burst pipe, a broken lock.

&#x20;   It is asked live, every time: a room can go out of service while a booking of it is being made."""



&#x20;   def in\_service(self, room: Room) -> bool: ...



class PostgresFrontDesk:

&#x20;   """P12c: reads rooms.in\_service on the caller's session, so the answer is part of that transaction."""



&#x20;   def \_\_init\_\_(self, session: Session) -> None:

&#x20;       self.\_session = session



&#x20;   def in\_service(self, room: Room) -> bool:

&#x20;       return bool(self.\_session.execute(text("SELECT in\_service FROM rooms WHERE number = :room"),

&#x20;                                         {"room": room.number}).scalar())

Completed example: the three steps of a booking

Your booking service

Copy code

C#

Python

Java

Go

JavaScript

Dart

def hold(self, guest: Guest, room: Room, stay: DateRange) -> BookingResult:

&#x20;   """Saga step 1: write the reservation as Pending, which holds the room. Nothing is paid yet."""

&#x20;   if not stay.is\_valid():

&#x20;       return BookingResult("InvalidDates")

&#x20;   if not self.front\_desk.in\_service(room) or self.store.has\_overlap(room, stay):

&#x20;       return BookingResult("Unavailable")



&#x20;   time.sleep(self.slow\_step\_seconds)  # 0 normally; the race tool makes this step slow



&#x20;   reservation = Reservation(self.store.next\_reservation\_id(), guest, room, stay)  # born Pending

&#x20;   try:

&#x20;       self.store.save(reservation)

&#x20;   except OverlapRejected:

&#x20;       # Another request saved an overlapping reservation after our check and before our save.

&#x20;       # The check was honest when it ran; it had simply stopped being true. The guest gets the

&#x20;       # same answer either way.

&#x20;       return BookingResult("Unavailable")

&#x20;   return BookingResult("Held", reservation.id)



def can\_confirm(self, reservation\_id: str) -> bool:

&#x20;   """Saga step 3, asked first: is the held room still in service? The front desk has the last word."""

&#x20;   reservation = self.store.find(reservation\_id)

&#x20;   return reservation is not None and self.front\_desk.in\_service(reservation.room)



def confirm(self, reservation\_id: str) -> None:

&#x20;   """Saga step 3: the reservation is Confirmed, and its confirmation is written in the same

&#x20;   transaction - the outbox row. A note that cannot be written fails the step."""

&#x20;   reservation = self.store.find(reservation\_id)

&#x20;   if reservation is None or not reservation.confirm():

&#x20;       raise LookupError(f"There is no held reservation {reservation\_id} to confirm.")

&#x20;   # Notifications gets its own message: the five fields it needs, not the Reservation.

&#x20;   self.notifications.send\_confirmation(

&#x20;       Confirmation(reservation.id, reservation.guest.email, reservation.room.number,

&#x20;                    reservation.stay.check\_in, reservation.stay.check\_out))



def release(self, reservation\_id: str) -> None:

&#x20;   """The saga decided "not booked": the held room is let go. Already let go is fine."""

&#x20;   reservation = self.store.find(reservation\_id)

&#x20;   if reservation is not None:

&#x20;       reservation.release()

Completed example: the saga

Every step after the first starts its transaction with the compare-and-set on saga\_runs: if another driver moved the run first, the UPDATE changes 0 rows and this driver stops.



Your saga file

Copy code

C#

Python

Java

Go

JavaScript

Dart

\# The states a booking that goes well passes through, in order...

ROOM\_RESERVED, CHARGED, DONE = "room\_reserved", "charged", "done"

\# ...and the ones a booking that was not made ends in. These describe only the money: the room was let

\# go in the transaction that decided "not booked".

COMPENSATING, COMPENSATED, STUCK = "compensating", "compensated", "stuck"

UNFINISHED = (ROOM\_RESERVED, CHARGED, COMPENSATING)





class Outcome(Enum):

&#x20;   """What the guest is told - written down with the decision, so a repeat is told the same."""

&#x20;   BOOKED = "Booked"

&#x20;   DEPOSIT\_DECLINED = "DepositDeclined"

&#x20;   # A charge and its refund are not P12b's Unavailable or NotBooked, which promised "nothing was taken":

&#x20;   # they get titles of their own, and the old titles keep their meaning.

&#x20;   ROOM\_WITHDRAWN = "RoomWithdrawn"

&#x20;   DEPOSIT\_UNCONFIRMED = "DepositUnconfirmed"





@dataclass(frozen=True)

class SagaRun:

&#x20;   """One row of saga\_runs."""

&#x20;   reservation\_id: str

&#x20;   state: str

&#x20;   guest\_email: str

&#x20;   amount: Decimal

&#x20;   charge\_request: str

&#x20;   refund\_request: str | None = None

&#x20;   outcome: Outcome | None = None

&#x20;   note: str | None = None



class BookingSaga:

&#x20;   """The orchestrator. after\_charge is where Step 4's crash switch stops the app; rooms\_changed is

&#x20;   called after every committed step that held or let go of a room (the search cache)."""



&#x20;   def \_\_init\_\_(self, hotel: Hotel, card: CardCompany,

&#x20;                after\_charge: Callable\[\[str], None] = lambda charge\_request: None,

&#x20;                rooms\_changed: Callable\[\[], None] = lambda: None) -> None:

&#x20;       self.\_hotel = hotel

&#x20;       self.\_card = card

&#x20;       self.\_after\_charge = after\_charge

&#x20;       self.\_rooms\_changed = rooms\_changed



&#x20;   def book(self, guest: Guest, room: Room, stay: DateRange, key: str | None = None,

&#x20;            request\_hash: str = "") -> SagaAnswer:

&#x20;       started = self.\_hotel(lambda work: self.\_hold(work, guest, room, stay, key, request\_hash))

&#x20;       if isinstance(started, SagaAnswer):

&#x20;           return started

&#x20;       self.\_rooms\_changed()

&#x20;       self.\_drive(started)

&#x20;       return self.\_hotel(lambda work: answer(work.runs.find(started.reservation\_id), started.reservation\_id))



&#x20;   def resume\_unfinished(self) -> list\[tuple\[str, str, str]]:

&#x20;       """At start, before the app takes requests: every unfinished run, driven on from its state.

&#x20;       Returns (reservation, state it was found in, state it ended in) for each."""

&#x20;       resumed = \[]

&#x20;       for run in self.\_hotel(lambda work: work.runs.unfinished()):

&#x20;           self.\_drive(run)

&#x20;           after = self.\_hotel(lambda work: work.runs.find(run.reservation\_id))

&#x20;           resumed.append((run.reservation\_id, run.state, after.state))

&#x20;       return resumed



&#x20;   # ---------------------------------------------------------------- step 1, in the request's transaction



&#x20;   def \_hold(self, work: HotelWork, guest: Guest, room: Room, stay: DateRange, key: str | None,

&#x20;             request\_hash: str) -> SagaRun | SagaAnswer:

&#x20;       if key is not None:

&#x20;           claim = work.keys.claim(key, request\_hash)

&#x20;           if not claim.claimed:

&#x20;               if claim.stored\_hash != request\_hash:

&#x20;                   return SagaAnswer(key\_reused=True)

&#x20;               return answer(work.runs.find(claim.stored\_reservation\_id), claim.stored\_reservation\_id)

&#x20;       held = work.service.hold(guest, room, stay)

&#x20;       if held.reservation\_id is None:

&#x20;           if key is not None:

&#x20;               work.keys.release(key)  # refused before anything was written: a later attempt may try again

&#x20;           return SagaAnswer(refused=held.outcome)

&#x20;       # The reservation (Pending), its run and its key: one transaction, because they share a database.

&#x20;       run = SagaRun(held.reservation\_id, ROOM\_RESERVED, guest.email, DEPOSIT\_PER\_NIGHT \* stay.nights(),

&#x20;                     charge\_request=f"c-{held.reservation\_id}")

&#x20;       work.runs.start(run)

&#x20;       if key is not None:

&#x20;           work.keys.complete(key, held.reservation\_id)

&#x20;       return run



&#x20;   # ---------------------------------------------------------------- steps 2 to 4



def \_drive(self, run: SagaRun) -> None:

&#x20;   # Each step hands on the run as it now stands, so the next step writes what this one decided.

&#x20;   try:

&#x20;       if run.state == ROOM\_RESERVED:

&#x20;           run = self.\_charge(run)

&#x20;       if run.state == CHARGED:

&#x20;           run = self.\_confirm(run)

&#x20;       if run.state == COMPENSATING:

&#x20;           self.\_refund(run)

&#x20;   except LostRace:

&#x20;       pass  # another driver has this run; its decision is in saga\_runs for the answer



def \_charge(self, run: SagaRun) -> SagaRun:

&#x20;   # The request id was made once, in step 1, and is sent unchanged on every attempt: the card

&#x20;   # company answers a charge it has already made from its own record, and takes nothing twice.

&#x20;   charged = self.\_card.charge(run.charge\_request, run.reservation\_id, run.guest\_email, run.amount)

&#x20;   if charged == ChargeStatus.CHARGED:

&#x20;       self.\_after\_charge(run.charge\_request)

&#x20;       moved = replace(run, state=CHARGED)

&#x20;       self.\_hotel(lambda work: move(work, moved, ROOM\_RESERVED))

&#x20;       return moved

&#x20;   if charged == ChargeStatus.DECLINED:

&#x20;       # Nothing was taken, so nothing is owed: straight to compensated.

&#x20;       return self.\_not\_booked(replace(run, state=COMPENSATED, outcome=Outcome.DEPOSIT\_DECLINED), ROOM\_RESERVED)

&#x20;   # Unavailable: nobody knows whether the money moved. The amends assume it did - a refund of a

&#x20;   # charge the card company never made voids it instead.

&#x20;   return self.\_not\_booked(replace(run, state=COMPENSATING, outcome=Outcome.DEPOSIT\_UNCONFIRMED,

&#x20;                                   refund\_request=f"r-{run.reservation\_id}"), ROOM\_RESERVED)



def \_confirm(self, run: SagaRun) -> SagaRun:

&#x20;   def confirm(work: HotelWork) -> SagaRun:

&#x20;       if work.service.can\_confirm(run.reservation\_id):

&#x20;           booked = replace(run, state=DONE, outcome=Outcome.BOOKED)

&#x20;           move(work, booked, CHARGED)  # the first write of the step

&#x20;           work.service.confirm(run.reservation\_id)  # Confirmed, and the outbox row

&#x20;           return booked

&#x20;       # The front desk says no: the room went out of service while the deposit was being taken.

&#x20;       refused = replace(run, state=COMPENSATING, outcome=Outcome.ROOM\_WITHDRAWN,

&#x20;                         refund\_request=f"r-{run.reservation\_id}")

&#x20;       decide\_not\_booked(work, refused, CHARGED)

&#x20;       return refused



&#x20;   decided = self.\_hotel(confirm)

&#x20;   self.\_rooms\_changed()

&#x20;   return decided



def \_refund(self, run: SagaRun) -> None:

&#x20;   refund\_request = run.refund\_request or f"r-{run.reservation\_id}"

&#x20;   refunded = self.\_card.refund(refund\_request, run.charge\_request, run.reservation\_id, run.guest\_email,

&#x20;                                run.amount)

&#x20;   if refunded == RefundStatus.REFUNDED:

&#x20;       self.\_hotel(lambda work: move(work, replace(run, state=COMPENSATED), COMPENSATING))

&#x20;   elif refunded == RefundStatus.REFUSED:

&#x20;       # Retrying will not help: the card is closed. Written down, so a person finds it.

&#x20;       note = f"refund {refund\_request} refused: the card is closed"

&#x20;       self.\_hotel(lambda work: move(work, replace(run, state=STUCK, note=note), COMPENSATING))

&#x20;   # Unavailable: the run stays compensating, and the next start tries the refund again.



def \_not\_booked(self, decided: SagaRun, from\_state: str) -> SagaRun:

&#x20;   self.\_hotel(lambda work: decide\_not\_booked(work, decided, from\_state))

&#x20;   self.\_rooms\_changed()

&#x20;   return decided



def move(work: HotelWork, run: SagaRun, from\_state: str) -> None:

&#x20;   """The compare-and-set, always a step's first write: if another driver got there first, the whole

&#x20;   transaction rolls back and this driver stops."""

&#x20;   if not work.runs.move(run, from\_state):

&#x20;       raise LostRace(f"{run.reservation\_id} is no longer {from\_state}")





def decide\_not\_booked(work: HotelWork, decided: SagaRun, from\_state: str) -> None:

&#x20;   """The decision "not booked", in one transaction: the run's new state, the room let go, the key freed.

&#x20;   The room does not wait for the refund - that is the card company's business, and may take a while."""

&#x20;   move(work, decided, from\_state)

&#x20;   work.service.release(decided.reservation\_id)

&#x20;   work.keys.release\_for(decided.reservation\_id)





def answer(run: SagaRun | None, reservation\_id: str | None) -> SagaAnswer:

&#x20;   """What a request - or a repeat with the same key - is told about one run."""

&#x20;   if run is None:

&#x20;       return SagaAnswer(reservation\_id, Outcome.BOOKED)  # a key from before the saga: P11's answer

&#x20;   if run.outcome is None:

&#x20;       return SagaAnswer(reservation\_id, in\_progress=True)

&#x20;   return SagaAnswer(reservation\_id, run.outcome)

Completed example: where the runs are kept, and the wiring

The storage and the HTTP mapping are complete in your runnable ZIP too; copy them if you are short of time.



Your saga file and your wiring file

Copy code

C#

Python

Java

Go

JavaScript

Dart

class PostgresSagaLog:

&#x20;   """saga\_runs in the hotel database, on the session of the step's own transaction."""



&#x20;   COLUMNS = "reservation\_id, state, guest\_email, amount, charge\_request, refund\_request, outcome, note"



&#x20;   def \_\_init\_\_(self, session: Session) -> None:

&#x20;       self.\_session = session



&#x20;   def start(self, run: SagaRun) -> None:

&#x20;       self.\_session.execute(text(

&#x20;           "INSERT INTO saga\_runs (reservation\_id, state, guest\_email, amount, charge\_request)"

&#x20;           " VALUES (:id, :state, :guest, :amount, :charge)"),

&#x20;           {"id": run.reservation\_id, "state": run.state, "guest": run.guest\_email, "amount": run.amount,

&#x20;            "charge": run.charge\_request})



&#x20;   def move(self, run: SagaRun, from\_state: str) -> bool:

&#x20;       changed = self.\_session.execute(text(

&#x20;           "UPDATE saga\_runs SET state = :state, refund\_request = :refund, outcome = :outcome, note = :note,"

&#x20;           " updated\_at = now() WHERE reservation\_id = :id AND state = :from\_state"),

&#x20;           {"state": run.state, "refund": run.refund\_request, "note": run.note, "id": run.reservation\_id,

&#x20;            "outcome": None if run.outcome is None else run.outcome.value, "from\_state": from\_state}).rowcount

&#x20;       return changed == 1



&#x20;   def find(self, reservation\_id: str) -> SagaRun | None:

&#x20;       row = self.\_session.execute(text(f"SELECT {self.COLUMNS} FROM saga\_runs WHERE reservation\_id = :id"),

&#x20;                                   {"id": reservation\_id}).first()

&#x20;       return None if row is None else to\_run(row)



&#x20;   def unfinished(self) -> list\[SagaRun]:

&#x20;       rows = self.\_session.execute(text(

&#x20;           f"SELECT {self.COLUMNS} FROM saga\_runs WHERE state IN ('room\_reserved', 'charged', 'compensating')"

&#x20;           " ORDER BY reservation\_id")).all()

&#x20;       return \[to\_run(row) for row in rows]





def to\_run(row) -> SagaRun:

&#x20;   return SagaRun(row.reservation\_id, row.state, row.guest\_email, Decimal(row.amount), row.charge\_request,

&#x20;                  row.refund\_request, None if row.outcome is None else Outcome(row.outcome), row.note)



\# P12c Step 3: the card company's database. A stopped one must answer at once, so a booking is

\# refused in two seconds rather than hanging; pool\_pre\_ping connects afresh after a restart.

card = PostgresCardCompany(create\_engine(

&#x20;   f"postgresql+psycopg://hotel:hotel@localhost:{os.getenv('HOTEL\_PAYMENTS\_PORT', '5434')}/payments",

&#x20;   pool\_pre\_ping=True, connect\_args={"connect\_timeout": 2}))



def hotel(work: Callable\[\[HotelWork], T]) -> T:

&#x20;   # P12c: one step of the saga is one hotel transaction - the reservations, the keys and saga\_runs

&#x20;   # on one session. It commits when work returns; an exception rolls everything back.

&#x20;   with Session(engine) as session, session.begin():

&#x20;       store = PostgresReservationStore(session, rooms)

&#x20;       service = BookingService(rooms, CountingReservationStore(store, stats), PostgresFrontDesk(session),

&#x20;                                OutboxNotificationSender(session), slow\_step\_seconds=slow\_step)

&#x20;       done = work(HotelWork(service, PostgresIdempotencyStore(session), PostgresSagaLog(session)))

&#x20;       store.save\_changes()

&#x20;       return done



def after\_charge(charge\_request: str) -> None:

&#x20;   # Step 4: the card company has taken the money, and the saga has not written it down yet.

&#x20;   if os.getenv("HOTEL\_CRASH\_AFTER\_CHARGE") == "1":

&#x20;       print(f"HOTEL\_CRASH\_AFTER\_CHARGE: {charge\_request} is charged and the run still says room\_reserved"

&#x20;             " - stopping now.", flush=True)

&#x20;       os.\_exit(1)



def rooms\_changed() -> None:

&#x20;   # P12c: the search cache must not decide a booking. A cache that cannot be reached is said once per

&#x20;   # step and skipped: the answer it could not clear expires by itself within 30 seconds.

&#x20;   try:

&#x20;       cache.invalidate()

&#x20;   except RedisError:

&#x20;       print("Search cache: not cleared - a search can be up to 30 seconds old.", flush=True)



saga = BookingSaga(hotel, card, after\_charge, rooms\_changed=rooms\_changed)



def to\_http(answer: SagaAnswer) -> JSONResponse:

&#x20;   """Turns the saga's answer into an HTTP status code and a JSON body (L04)."""

&#x20;   if answer.outcome == Outcome.BOOKED:

&#x20;       # The confirmation is a row in the same commit as the booking (the outbox): it cannot fail apart.

&#x20;       return JSONResponse({"id": answer.reservation\_id, "status": "Confirmed", "notificationFailed": False}, 201)

&#x20;   if answer.outcome == Outcome.DEPOSIT\_DECLINED:

&#x20;       return problem(402, "DepositDeclined", "The card company declined the deposit for this stay. Nothing was taken.")

&#x20;   if answer.outcome == Outcome.ROOM\_WITHDRAWN:

&#x20;       return problem(409, "RoomWithdrawn", "The room went out of service before the booking could be confirmed. "

&#x20;                                            "Any deposit taken is being refunded.")

&#x20;   if answer.outcome == Outcome.DEPOSIT\_UNCONFIRMED:

&#x20;       return problem(503, "DepositUnconfirmed", "The card company did not answer, so nothing was booked. "

&#x20;                                                 "Any deposit it took will be refunded.")

&#x20;   if answer.in\_progress:

&#x20;       response = problem(409, "BookingInProgress", "This booking is still being made. Send the same request "

&#x20;                                                    "again in a moment.")

&#x20;       response.headers\["Retry-After"] = "1"

&#x20;       return response

&#x20;   if answer.key\_reused:

&#x20;       return problem(422, "IdempotencyKeyReused", "This key was used for a different request.")

&#x20;   if answer.refused == "Unavailable":

&#x20;       return problem(409, "Unavailable", "The room is booked, or out of service, for at least one night of this stay.")

&#x20;   return problem(400, "InvalidDates", "checkOut must be after checkIn.")

Completed example: the tests you write first

Your saga tests

Copy code

C#

Python

Java

Go

JavaScript

Dart

class Hotel:

&#x20;   """One hotel - store, keys, saga\_runs, front desk, card company - shared by every saga built on it."""



&#x20;   def \_\_init\_\_(self) -> None:

&#x20;       self.store = InMemoryReservationStore()

&#x20;       self.keys = InMemoryIdempotencyStore()

&#x20;       self.runs = InMemorySagaLog()

&#x20;       self.desk = InMemoryFrontDesk()

&#x20;       self.card = InMemoryCardCompany(STARTING\_BALANCES)

&#x20;       self.sender = CountingSender()



&#x20;   def saga(self, after\_charge=lambda charge\_request: None) -> BookingSaga:

&#x20;       service = BookingService(\[R8], self.store, self.desk, self.sender)

&#x20;       return BookingSaga(lambda work: work(HotelWork(service, self.keys, self.runs)), self.card, after\_charge)



&#x20;   def state(self, reservation\_id: str = "R101") -> str:

&#x20;       return self.runs.find(reservation\_id).state





class SagaTests(unittest.TestCase):

&#x20;   def test\_a\_booking\_that\_goes\_well\_ends\_done\_with\_one\_charge(self) -> None:

&#x20;       hotel = Hotel()



&#x20;       answer = hotel.saga().book(NORA, R8, STAY)



&#x20;       self.assertEqual(Outcome.BOOKED, answer.outcome)

&#x20;       self.assertEqual("done", hotel.state())

&#x20;       self.assertEqual("Confirmed", hotel.store.find("R101").status.value)

&#x20;       self.assertEqual({"c-R101": ("charge", Decimal(240))}, hotel.card.charges)

&#x20;       self.assertEqual(\["R101"], hotel.sender.sent)



&#x20;   def test\_a\_declined\_deposit\_lets\_the\_room\_go\_and\_frees\_the\_key(self) -> None:

&#x20;       hotel = Hotel()



&#x20;       answer = hotel.saga().book(ALI, R8, STAY, key="k-ali", request\_hash="ali")



&#x20;       self.assertEqual(Outcome.DEPOSIT\_DECLINED, answer.outcome)

&#x20;       self.assertEqual("compensated", hotel.state())

&#x20;       self.assertEqual("Cancelled", hotel.store.find("R101").status.value)

&#x20;       self.assertTrue(hotel.keys.claim("k-ali", "ali").claimed, "a later attempt with the key books afresh")



&#x20;   def test\_a\_room\_that\_goes\_out\_of\_service\_is\_refunded\_and\_let\_go(self) -> None:

&#x20;       hotel = Hotel()



&#x20;       # Between the charge and the confirm, the front desk takes R8 out of service.

&#x20;       answer = hotel.saga(after\_charge=lambda request: hotel.desk.out\_of\_service.add("R8")).book(NORA, R8, STAY)



&#x20;       self.assertEqual(Outcome.ROOM\_WITHDRAWN, answer.outcome)

&#x20;       self.assertEqual("compensated", hotel.state())

&#x20;       self.assertEqual("Cancelled", hotel.store.find("R101").status.value)

&#x20;       self.assertEqual(\["charge c-R101", "refund r-R101"], hotel.card.calls)

&#x20;       self.assertEqual(Decimal(500), hotel.card.balances\["nora@example.com"], "charged, then given back")



&#x20;   def test\_a\_refund\_the\_card\_refuses\_leaves\_the\_run\_stuck\_for\_a\_person(self) -> None:

&#x20;       hotel = Hotel()



&#x20;       def out\_of\_service\_and\_card\_closed(request: str) -> None:

&#x20;           hotel.desk.out\_of\_service.add("R8")

&#x20;           hotel.card.closed.add("nora@example.com")



&#x20;       answer = hotel.saga(after\_charge=out\_of\_service\_and\_card\_closed).book(NORA, R8, STAY)



&#x20;       self.assertEqual(Outcome.ROOM\_WITHDRAWN, answer.outcome, "the guest is told what was decided")

&#x20;       self.assertEqual("stuck", hotel.state())

&#x20;       self.assertEqual("refund r-R101 refused: the card is closed", hotel.runs.find("R101").note)

&#x20;       self.assertEqual("Cancelled", hotel.store.find("R101").status.value, "the room does not wait for the money")

&#x20;       self.assertEqual(Decimal(260), hotel.card.balances\["nora@example.com"], "the 240 is still owed")



&#x20;   def test\_a\_run\_resumed\_after\_a\_crash\_charges\_the\_card\_once(self) -> None:

&#x20;       hotel = Hotel()



&#x20;       def crash(request: str) -> None:

&#x20;           raise Crash(request)



&#x20;       with self.assertRaises(Crash):

&#x20;           hotel.saga(after\_charge=crash).book(NORA, R8, STAY)  # charged, then the app dies

&#x20;       self.assertEqual("room\_reserved", hotel.state(), "the run never heard about the charge")



&#x20;       resumed = hotel.saga().resume\_unfinished()  # the restarted app



&#x20;       self.assertEqual(\[("R101", "room\_reserved", "done")], resumed)

&#x20;       self.assertEqual(\["charge c-R101", "charge c-R101"], hotel.card.calls, "the same request id, sent again")

&#x20;       self.assertEqual({"c-R101": ("charge", Decimal(240))}, hotel.card.charges, "and taken once")

A declined card: amends, not a rollback

Step 3: Ali's card is declined, so the saga lets the room go - in one transaction

1\. POST ali-r7.json

Ali's phone

App instance

the saga

Hotel database

saga\_runs

Card company

1\. Ali books R7 for 25-27 November: a deposit of 240.



Back

Play

Next

Restart

Step 1 of 6

Nothing was taken, so nothing is owed: the run goes straight to compensated. The reservation is Cancelled, the room is free and the Idempotency-Key is freed, all in the transaction that decides "not booked".

Explain this diagram step by step

Legend: what the lines and shapes mean

Read the diagram as text

Completed example: two bookings

curl.exe, from the hotel-booking folder

Copy output

curl.exe -i -X POST http://localhost:5080/reservations -H "Content-Type: application/json" --data "@docs/requests/maya-r7.json"

HTTP/1.1 201 Created



{"id":"R101","status":"Confirmed","notificationFailed":false}



curl.exe -i -X POST http://localhost:5080/reservations -H "Content-Type: application/json" --data "@docs/requests/ali-r7.json"

HTTP/1.1 402 Payment Required



{"title":"DepositDeclined","status":402,"detail":"The card company declined the deposit for this stay. Nothing was taken."}

Completed example: what both databases hold

psql

Copy output

\-- the hotel database

SELECT id, guest\_name, room, status FROM reservations ORDER BY id;

&#x20; id  | guest\_name | room |  status

\------+------------+------+-----------

&#x20;R101 | Maya       | R7   | Confirmed

&#x20;R102 | Ali        | R7   | Cancelled

(2 rows)



SELECT reservation\_id, state, charge\_request, outcome FROM saga\_runs ORDER BY reservation\_id;

&#x20;reservation\_id |    state    | charge\_request |     outcome

\----------------+-------------+----------------+-----------------

&#x20;R101           | done        | c-R101         | Booked

&#x20;R102           | compensated | c-R102         | DepositDeclined

(2 rows)



\-- the payments database: the card company

SELECT request\_id, kind, amount FROM charges ORDER BY request\_id;

&#x20;request\_id |   kind   | amount

\------------+----------+--------

&#x20;c-R101     | charge   | 240.00

&#x20;c-R102     | declined |   0.00

(2 rows)



SELECT guest\_email, balance FROM accounts WHERE guest\_email IN ('maya@example.com', 'ali@example.com') ORDER BY guest\_email;

&#x20;  guest\_email    | balance

\------------------+---------

&#x20;ali@example.com  |  100.00

&#x20;maya@example.com |  260.00

(2 rows)

Every answer of a booking, and what it leaves

Answer	Hotel database	Card company

201	Confirmed; run done; the confirmation note	One charge

402 DepositDeclined	Cancelled; run compensated	A declined record, nothing taken

409 Unavailable, at once	Nothing: the room was booked or out of service before anything was written	Nothing

409 RoomWithdrawn	Cancelled; run compensating, then compensated (or stuck)	A charge, then its refund

503 DepositUnconfirmed	Cancelled; run compensating until the app next starts and the card company answers	Nothing - or a charge that a void or a refund puts right

409 BookingInProgress	A repeat of a booking still being made: send it again in a moment	-

Why two new titles, not the old ones

An app written for P12b reads 409 Unavailable and 503 NotBooked as "nothing was taken", and tells the guest so. A charge followed by its refund is a different answer, so it gets a name of its own - RoomWithdrawn and DepositUnconfirmed - and the old titles keep their old meaning. That app has treated a title it does not know as a plain 409 or 503 since P12b, so the new names break nothing.



Your turn · make the booking a saga

Each test first, then the code.



Change db/init.sql and db/payments.sql as above. Recreate the databases so the scripts run: docker compose down -v, then docker compose up -d --wait.

Copy in the card company. Add the five saga tests. Run your checks: they fail.

Add Pending and the front desk, split BookingService into hold, confirm and release, add the saga and its storage, and wire it as in the example. Delete the two-phase commit coordinator and its tests: the card company does not speak it.

Run your checks: 40 green (Python: 37 tests, then "Contracts: 3 kept").

Start the app. Book docs/requests/maya-r7.json: 201. Book docs/requests/ali-r7.json: 402.

Run the queries above in psql: R101 done with one charge, R102 compensated with a declined record, Ali still has 100.

Create docs/saga-trace.md and fill in the Step 3 table.

When you finish, you have: A booking made of three commits, with its progress in saga\_runs, the deposit taken by the card company at 120 EUR a night, and 40 green checks.


Step 4 · When a later step is refused

The card company takes Nora's money and the app dies before writing it down. Then the room goes out of service and her card is closed. What does the saga do with a step it cannot finish?



The app dies after the charge

Step 4: the card company takes Nora's 240, and the app dies before writing it down

1\. POST nora-r8.json

Nora's phone

App instance

the saga

Hotel database

saga\_runs

Card company

1\. Nora books R8 for 20-22 November.



Back

Play

Next

Restart

Step 1 of 6

The card company has c-R103; saga\_runs still says room\_reserved. Nora's request got no answer. R103 stays Pending, and holds R8 for those nights even with the app stopped.

Explain this diagram step by step

Legend: what the lines and shapes mean

Read the diagram as text

Completed example: what the crash leaves

curl.exe, the app's terminal, and psql

Copy output

curl.exe -i -X POST http://localhost:5080/reservations -H "Content-Type: application/json" --data "@docs/requests/nora-r8.json"

curl: (56) Recv failure: Connection was reset



\# the app's terminal, its last line

HOTEL\_CRASH\_AFTER\_CHARGE: c-R103 is charged and the run still says room\_reserved - stopping now.



\-- the hotel database

SELECT reservation\_id, state, charge\_request, outcome FROM saga\_runs WHERE reservation\_id = 'R103';

&#x20;reservation\_id |     state     | charge\_request | outcome

\----------------+---------------+----------------+---------

&#x20;R103           | room\_reserved | c-R103         |

(1 row)



SELECT id, room, check\_in, check\_out, status FROM reservations WHERE id = 'R103';

&#x20; id  | room |  check\_in  | check\_out  | status

\------+------+------------+------------+---------

&#x20;R103 | R8   | 2026-11-20 | 2026-11-22 | Pending

(1 row)



\-- the payments database

SELECT request\_id, kind, amount FROM charges WHERE reservation\_id = 'R103';

&#x20;request\_id |  kind  | amount

\------------+--------+--------

&#x20;c-R103     | charge | 240.00

(1 row)

Completed example: Pending holds the room, with no app running

psql

Copy output

\-- the hotel database: somebody tries to book R8 for 21-23 November by hand

INSERT INTO reservations (id, guest\_name, guest\_email, room, check\_in, check\_out, status)

VALUES ('R999', 'Omar', 'omar@example.com', 'R8', '2026-11-21', '2026-11-23', 'Confirmed');

ERROR:  conflicting key value violates exclusion constraint "reservations\_no\_overlap"

DETAIL:  Key (room, daterange(check\_in, check\_out, '\[)'::text))=(R8, \[2026-11-21,2026-11-23)) conflicts with existing key (room, daterange(check\_in, check\_out, '\[)'::text))=(R8, \[2026-11-20,2026-11-22)).

The restart carries R103 on

Step 4: the restarted app carries R103 on - and the refund it owes is refused

1\. R8 out of service

You

psql

App instance

recovery

R8 out of service

Hotel database

saga\_runs

Card company

1\. The front desk takes R8 out of service - a burst pipe: UPDATE rooms SET in\_service = false.



Back

Play

Next

Restart

Step 1 of 8

The charge is asked again and answered from the card company's record. The front desk refuses R8, so the room is let go and a refund is owed; the closed card refuses it, and the run lands in the in-tray.

Explain this diagram step by step

Legend: what the lines and shapes mean

Read the diagram as text

Completed example: recovery, before the app takes a single request

The same code a request runs, started from what saga\_runs says - so a resumed charge is the same charge, with the same request id.



Your saga file and your wiring file

Copy code

C#

Python

Java

Go

JavaScript

Dart

def resume\_unfinished(self) -> list\[tuple\[str, str, str]]:

&#x20;   """At start, before the app takes requests: every unfinished run, driven on from its state.

&#x20;   Returns (reservation, state it was found in, state it ended in) for each."""

&#x20;   resumed = \[]

&#x20;   for run in self.\_hotel(lambda work: work.runs.unfinished()):

&#x20;       self.\_drive(run)

&#x20;       after = self.\_hotel(lambda work: work.runs.find(run.reservation\_id))

&#x20;       resumed.append((run.reservation\_id, run.state, after.state))

&#x20;   return resumed



\# P12c Step 4: before the app takes a single request, every booking a crash left halfway is carried

\# on from what saga\_runs says - the same code a request runs, so a resumed charge is the same charge.

for reservation\_id, found, ended in saga.resume\_unfinished():

&#x20;   print(f"Recovery: {reservation\_id} was {found}, now {ended}.", flush=True)

Completed example: the test of a repeat while a booking is unfinished

Your API tests

Copy code

C#

Python

Java

Go

JavaScript

Dart

class CrashForTest(Exception):

&#x20;   """Stands in for the app dying after the card company took the money."""





class SagaAnswerTests(unittest.TestCase):

&#x20;   def test\_a\_repeat\_while\_the\_booking\_is\_unfinished\_is\_told\_to\_wait(self) -> None:

&#x20;       def crash(charge\_request: str) -> None:

&#x20;           raise CrashForTest(charge\_request)



&#x20;       client = TestClient(new\_app(after\_charge=crash)\[0])

&#x20;       with self.assertRaises(CrashForTest):

&#x20;           client.post("/reservations", json=MAYA, headers={"Idempotency-Key": "k-7f3a"})



&#x20;       repeat = client.post("/reservations", json=MAYA, headers={"Idempotency-Key": "k-7f3a"})



&#x20;       self.assertEqual(409, repeat.status\_code)

&#x20;       self.assertEqual("BookingInProgress", repeat.json()\["title"])

&#x20;       self.assertEqual("1", repeat.headers\["Retry-After"])

Completed example: two things break, and the app starts again

psql, then the app's terminal and psql

Copy output

\-- the hotel database: the front desk takes R8 out of service

UPDATE rooms SET in\_service = false WHERE number = 'R8';

UPDATE 1



\-- the payments database: Nora's card is closed

UPDATE accounts SET closed = true WHERE guest\_email = 'nora@example.com';

UPDATE 1



\# start the app again, normally - its first line after starting:

Recovery: R103 was room\_reserved, now stuck.



\-- the hotel database

SELECT reservation\_id, state, outcome, note FROM saga\_runs WHERE reservation\_id = 'R103';

&#x20;reservation\_id | state |    outcome    |                   note

\----------------+-------+---------------+-------------------------------------------

&#x20;R103           | stuck | RoomWithdrawn | refund r-R103 refused: the card is closed

(1 row)



SELECT id, status FROM reservations WHERE id = 'R103';

&#x20; id  |  status

\------+-----------

&#x20;R103 | Cancelled

(1 row)



\-- the payments database

SELECT request\_id, kind, amount FROM charges WHERE reservation\_id = 'R103';

&#x20;request\_id |  kind  | amount

\------------+--------+--------

&#x20;c-R103     | charge | 240.00

(1 row)



SELECT guest\_email, balance, closed FROM accounts WHERE guest\_email = 'nora@example.com';

&#x20;  guest\_email    | balance | closed

\------------------+---------+--------

&#x20;nora@example.com |  260.00 | t

(1 row)

Completed example: the in-tray

One query, read by a person every day: every run nobody is driving - stuck, or left halfway.



psql

Copy output

SELECT reservation\_id, state, outcome, note FROM saga\_runs

WHERE state NOT IN ('done', 'compensated') ORDER BY reservation\_id;

&#x20;reservation\_id | state |    outcome    |                   note

\----------------+-------+---------------+-------------------------------------------

&#x20;R103           | stuck | RoomWithdrawn | refund r-R103 refused: the card is closed

(1 row)

What each run ends as, and who finishes it

Run	Ends as	Who finishes it

The card is declined	compensated	The saga, at once: nothing was taken

The room goes out of service, card open	compensated, with a refund	The saga: the room is let go, then the money given back

The room goes out of service, card closed	stuck	A person, from the in-tray: the 240 is owed and nothing automatic will pay it

The app dies between two steps	whatever the next start finishes it as	The saga, when the app starts again

Completed example: the same crash with an open card

the app's terminal and psql

Copy output

\# the app's first line after starting again:

Recovery: R104 was room\_reserved, now compensated.



\-- the payments database

SELECT request\_id, kind, amount FROM charges WHERE reservation\_id = 'R104' ORDER BY request\_id;

&#x20;request\_id |  kind  | amount

\------------+--------+--------

&#x20;c-R104     | charge | 240.00

&#x20;r-R104     | refund | 240.00

(2 rows)



SELECT guest\_email, balance FROM accounts WHERE guest\_email = 'maya@example.com';

&#x20;  guest\_email    | balance

\------------------+---------

&#x20;maya@example.com |  260.00

(1 row)

Completed example: docs/saga-trace.md

docs/saga-trace.md

Copy code

\# The booking as a saga



\## Step 3: hold, charge, confirm



| Booking | What happened | saga\_runs | Card company |

|---|---|---|---|

| R101, Maya, R7 | 201 | done, Booked | c-R101 charge 240.00 |

| R102, Ali, R7 | 402: 100 on his card | compensated, DepositDeclined | c-R102 declined 0.00 |



Ali's reservation is Cancelled, written in the same transaction as the decision - the room did not wait.



\## Step 4: a later step refused



\- Nora booked R8, 20-22 November, with HOTEL\_CRASH\_AFTER\_CHARGE=1. The card company took 240 under

&#x20; c-R103 and the app died: no answer to Nora, the run at room\_reserved, R103 Pending.

\- While the app was down, R103 held R8: an overlapping booking typed in psql was refused by

&#x20; reservations\_no\_overlap.

\- R8 out of service, Nora's card closed, app started: "Recovery: R103 was room\_reserved, now stuck."

&#x20; The charge was asked again under c-R103 and answered from the card company's record - still one

&#x20; charge. R103 was Cancelled; the refund r-R103 was refused because the card is closed.

\- The in-tray lists R103 with the note "refund r-R103 refused: the card is closed". Nora is owed 240,

&#x20; and a person has to pay it some other way.

\- The same with Maya's open card (R104): the refund went through, the run is compensated, 260.00.

How to start your app with the crash switch

Terminal 1

Copy output

C#

Python

Java

Go

JavaScript

Dart

$env:HOTEL\_CRASH\_AFTER\_CHARGE = "1"; python main.py



\# and afterwards, normally:

Remove-Item Env:HOTEL\_EMAIL\_SECONDS -ErrorAction SilentlyContinue; Remove-Item Env:HOTEL\_CRASH\_BEFORE\_MARK -ErrorAction SilentlyContinue; Remove-Item Env:HOTEL\_CRASH\_AFTER\_CHARGE -ErrorAction SilentlyContinue; python main.py

Your turn · a refund that cannot be made

Add the repeat test. Add the recovery at start and the crash switch. Run your checks: 41 green (Python: 38 tests, then "Contracts: 3 kept").

Start the app with the crash switch. Book docs/requests/nora-r8.json: no answer, and the app stops.

In psql: R103 is Pending and its run room\_reserved; the card company has c-R103. Try the overlapping INSERT above: refused.

Take R8 out of service and close Nora's card, as above.

Start the app normally. Its first line: Recovery: R103 was room\_reserved, now stuck. Check R103, its run, and Nora's 260.00 - and that c-R103 is still one row.

Run the in-tray query.

Write the Step 4 part of docs/saga-trace.md: what Nora is owed, and who has to pay it.

When you finish, you have: A saga that survives the app dying between its steps, a stuck run in the in-tray, 41 green checks and docs/saga-trace.md.


Step 5 · One counter per machine

The front desk's tablet keeps its own copy of a booking when the Wi-Fi drops. Two edits of one special request, made without seeing each other: the app must notice - not let a clock decide.



Three edits arrive

Step 5: three edits of R101's special request - accepted, refused, and kept as a clash

1\. late checkout, based on {}

Maya's phone

the version it read

Front-desk tablet

machine B, offline

App instance

machine A

Hotel database

1\. Maya's phone read R101 at version {} and asks for a late checkout, based on {}.



Back

Play

Next

Restart

Step 1 of 8

Each edit says which version it was based on, and the app compares counter by counter. Behind: refused. Exactly up to date: accepted and counted. Neither behind nor ahead: both kept for the front desk.

Explain this diagram step by step

Legend: what the lines and shapes mean

Read the diagram as text

What the app does with each comparison

basedOn against the stored version	What it means	What the app does

The same	The edit saw exactly what is stored	Stores it and counts it: A + 1. 200

Older	The edit missed a change that is stored	Refuses it. 409 VersionStale: read again, then change

Newer	The edit saw everything stored, and more	Stores it, keeping every counter it saw, then A + 1. 200

Neither	Each side has a change the other never saw	Keeps both in clashes. 409 EditClash: the front desk decides

What plays the second machine

The tablet keeps its own copy of R101 and counts its own changes as B. That is what makes it machine B and not just another client. We do not run it: docs/requests/front-desk-extra-bed.json is the message it sends when it reconnects.



With one database and ordinary clients a single version number would be enough. The vector is there because of the tablet.



Completed example: the column, the version and the clashes table

Recreate the databases so the scripts run: docker compose down -v, then docker compose up -d --wait.



db/init.sql

Copy SQL

\--   in reservations:

&#x20;   special\_request text  CHECK (char\_length(special\_request) BETWEEN 1 AND 200),

&#x20;   version         jsonb NOT NULL DEFAULT '{}',



CREATE TABLE clashes (

&#x20;   id             bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

&#x20;   reservation\_id text        NOT NULL,

&#x20;   kept\_request   text,

&#x20;   kept\_version   jsonb       NOT NULL,

&#x20;   other\_request  text,

&#x20;   other\_version  jsonb       NOT NULL,

&#x20;   noticed\_at     timestamptz NOT NULL DEFAULT now(),

&#x20;   UNIQUE NULLS NOT DISTINCT (reservation\_id, other\_version, other\_request)

);

Completed example: comparing two versions

Your reservations module

Copy code

C#

Python

Java

Go

JavaScript

Dart

class Comparison(Enum):

&#x20;   SAME = "same"    # the edit saw exactly what is stored

&#x20;   OLDER = "older"  # the edit missed a change that is stored: refuse it

&#x20;   NEWER = "newer"  # the edit saw everything stored, and more

&#x20;   CLASH = "clash"  # each side has a change the other never saw: keep both





def compare(based\_on: dict\[str, int], stored: dict\[str, int]) -> Comparison:

&#x20;   """Counter by counter; a machine missing from one side counts as 0 there."""

&#x20;   machines = set(based\_on) | set(stored)

&#x20;   pairs = \[(based\_on.get(machine, 0), stored.get(machine, 0)) for machine in machines]

&#x20;   if all(mine == theirs for mine, theirs in pairs):

&#x20;       return Comparison.SAME

&#x20;   if all(mine <= theirs for mine, theirs in pairs):

&#x20;       return Comparison.OLDER

&#x20;   if all(mine >= theirs for mine, theirs in pairs):

&#x20;       return Comparison.NEWER

&#x20;   return Comparison.CLASH





def advance(based\_on: dict\[str, int], stored: dict\[str, int], machine: str = MACHINE) -> dict\[str, int]:

&#x20;   """The version after this machine accepts an edit: every change either side has seen, plus one."""

&#x20;   merged = {name: max(based\_on.get(name, 0), stored.get(name, 0)) for name in set(based\_on) | set(stored)}

&#x20;   merged\[machine] = merged.get(machine, 0) + 1

&#x20;   return dict(sorted(merged.items()))



def edit\_special\_request(self, reservation\_id: str, text: str | None,

&#x20;                        based\_on: dict\[str, int]) -> SpecialRequestEdit:

&#x20;   """P12c Step 5: compare the version the edit was based on with the stored one, counter by counter."""

&#x20;   current = self.store.lock\_special\_request(reservation\_id)

&#x20;   if current is None or current.status != ReservationStatus.CONFIRMED:

&#x20;       return SpecialRequestEdit("NotFound")

&#x20;   if based\_on.get(MACHINE, 0) > current.version.get(MACHINE, 0):

&#x20;       return SpecialRequestEdit("Ahead")  # only this machine counts its own changes

&#x20;   comparison = compare(based\_on, current.version)

&#x20;   if comparison in (Comparison.SAME, Comparison.NEWER):

&#x20;       version = advance(based\_on, current.version)

&#x20;       self.store.write\_special\_request(reservation\_id, text, version)

&#x20;       return SpecialRequestEdit("Applied", text, version)

&#x20;   if comparison == Comparison.OLDER:

&#x20;       if current.text == text:

&#x20;           # The same edit again, after its reply was lost: it is already stored.

&#x20;           return SpecialRequestEdit("Applied", current.text, current.version)

&#x20;       return SpecialRequestEdit("Stale")

&#x20;   self.store.keep\_clash(reservation\_id, current, text, based\_on)

&#x20;   return SpecialRequestEdit("Clash")

Completed example: the store and the endpoint

Your store and your API

Copy code

C#

Python

Java

Go

JavaScript

Dart

def lock\_special\_request(self, reservation\_id: str) -> SpecialRequestState | None:

&#x20;   # FOR UPDATE: two edits of one booking at the same moment are compared one after the other,

&#x20;   # each against what the other left - never both against the same old version.

&#x20;   row = self.\_session.execute(text(

&#x20;       "SELECT status, special\_request, version FROM reservations WHERE id = :id FOR UPDATE"),

&#x20;       {"id": reservation\_id}).first()

&#x20;   if row is None:

&#x20;       return None

&#x20;   return SpecialRequestState(ReservationStatus(row.status), row.special\_request, dict(row.version))



def write\_special\_request(self, reservation\_id: str, request\_text: str | None, version: dict\[str, int]) -> None:

&#x20;   self.\_session.execute(text(

&#x20;       "UPDATE reservations SET special\_request = :request, version = CAST(:version AS jsonb) WHERE id = :id"),

&#x20;       {"request": request\_text, "version": json.dumps(version), "id": reservation\_id})



def keep\_clash(self, reservation\_id: str, kept: SpecialRequestState, other\_text: str | None,

&#x20;              other\_version: dict\[str, int]) -> None:

&#x20;   # ON CONFLICT DO NOTHING: the tablet sending the same edit twice is still one clash.

&#x20;   self.\_session.execute(text(

&#x20;       "INSERT INTO clashes (reservation\_id, kept\_request, kept\_version, other\_request, other\_version)"

&#x20;       " VALUES (:id, :kept, CAST(:kept\_version AS jsonb), :other, CAST(:other\_version AS jsonb))"

&#x20;       " ON CONFLICT DO NOTHING"),

&#x20;       {"id": reservation\_id, "kept": kept.text, "kept\_version": json.dumps(kept.version),

&#x20;        "other": other\_text, "other\_version": json.dumps(other\_version)})



def save\_changes(self) -> None:

&#x20;   """The end of the request: copy each loaded reservation's status to its row; SQLAlchemy writes what changed."""

&#x20;   for row, reservation in self.\_loaded:

&#x20;       row.status = reservation.status.value

&#x20;   # P11: flush, not commit. The idempotency key shares this transaction, so the unit of work

&#x20;   # in main.py commits the two together, or rolls the two back together.

&#x20;   self.\_session.flush()



def edit\_to\_http(edit: SpecialRequestEdit, reservation\_id: str) -> JSONResponse:

&#x20;   """P12c Step 5: what happened to one special-request edit."""

&#x20;   if edit.outcome == "Applied":

&#x20;       return JSONResponse({"id": reservation\_id, "specialRequest": edit.text, "version": edit.version})

&#x20;   if edit.outcome == "Stale":

&#x20;       return problem(409, "VersionStale", "Your copy is older than the reservation's: read it again, then make "

&#x20;                                           "your change.")

&#x20;   if edit.outcome == "Clash":

&#x20;       return problem(409, "EditClash", "This change and the reservation's were made without seeing each other. "

&#x20;                                        "Both are kept; the front desk will decide.")

&#x20;   if edit.outcome == "Ahead":

&#x20;       return problem(400, "InvalidRequest", "basedOn counts changes on machine A that machine A never made.")

&#x20;   return problem(404, "NotFound", f"There is no confirmed reservation {reservation\_id}.")





def parse\_edit(body: Any) -> tuple\[str | None, dict\[str, int]] | None:

&#x20;   """The special request and the version it was based on, or None if the body is not that."""

&#x20;   if not isinstance(body, dict) or "specialRequest" not in body or "basedOn" not in body:

&#x20;       return None

&#x20;   request\_text, based\_on = body\["specialRequest"], body\["basedOn"]

&#x20;   # null is the only way to say "nothing": an empty text is refused, not stored as a second "nothing".

&#x20;   if request\_text is not None and (not isinstance(request\_text, str)

&#x20;                                    or not 1 <= len(request\_text) <= SPECIAL\_REQUEST\_LIMIT):

&#x20;       return None

&#x20;   if not isinstance(based\_on, dict) or not all(

&#x20;           isinstance(name, str) and type(count) is int and 0 <= count <= MAX\_COUNTER for name, count in based\_on.items()):

&#x20;       return None

&#x20;   return request\_text, based\_on



\# P12c Step 5: the guest's special request, with the version it was based on.

@app.put("/reservations/{reservation\_id}/special-request")

def update\_special\_request(reservation\_id: str, body: Any = Body(None)) -> Response:

&#x20;   edit = parse\_edit(body)

&#x20;   if edit is None:

&#x20;       return problem(400, "InvalidRequest", EDIT\_DETAIL)

&#x20;   request\_text, based\_on = edit



&#x20;   def change(service: BookingService, \_keys: IdempotencyStore) -> Response:

&#x20;       return edit\_to\_http(service.edit\_special\_request(reservation\_id, request\_text, based\_on), reservation\_id)



&#x20;   answer = unit\_of\_work(change)

&#x20;   if answer.status\_code == 200:

&#x20;       own\_writes.remember(answer)  # P12: her next read must show her new version, not the replica's old one

&#x20;   return answer

Completed example: the tests you write first

Your version tests and API tests

Copy code

C#

Python

Java

Go

JavaScript

Dart

class VersionTests(unittest.TestCase):

&#x20;   def test\_an\_edit\_that\_saw\_exactly\_what\_is\_stored\_is\_the\_same(self) -> None:

&#x20;       self.assertEqual(Comparison.SAME, compare({"A": 2, "B": 1}, {"A": 2, "B": 1}))



&#x20;   def test\_an\_edit\_that\_missed\_a\_stored\_change\_is\_older(self) -> None:

&#x20;       self.assertEqual(Comparison.OLDER, compare({"A": 1, "B": 1}, {"A": 2, "B": 1}))



&#x20;   def test\_an\_edit\_that\_saw\_everything\_and\_more\_is\_newer\_and\_moves\_this\_machine\_on(self) -> None:

&#x20;       self.assertEqual(Comparison.NEWER, compare({"A": 1, "B": 1}, {"A": 1}))

&#x20;       self.assertEqual({"A": 2, "B": 1}, advance({"A": 1, "B": 1}, {"A": 1}))



&#x20;   def test\_two\_edits\_that\_never\_saw\_each\_other\_clash(self) -> None:

&#x20;       # The tablet's {"B": 1} has no A at all: a machine missing from one side counts as 0 there.

&#x20;       self.assertEqual(Comparison.CLASH, compare({"B": 1}, {"A": 1}))



def edit\_request(client: TestClient, text: str | None, based\_on: dict\[str, int]):

&#x20;   return client.put("/reservations/R101/special-request", json={"specialRequest": text, "basedOn": based\_on})





class SpecialRequestTests(unittest.TestCase):

&#x20;   """P12c Step 5: one counter per machine, compared on every edit."""



&#x20;   def test\_an\_edit\_based\_on\_the\_stored\_version\_is\_accepted\_and\_counted(self) -> None:

&#x20;       client = new\_client()

&#x20;       client.post("/reservations", json=MAYA)



&#x20;       accepted = edit\_request(client, "late checkout", {})



&#x20;       self.assertEqual(200, accepted.status\_code)

&#x20;       self.assertEqual({"id": "R101", "specialRequest": "late checkout", "version": {"A": 1}}, accepted.json())



&#x20;   def test\_an\_edit\_based\_on\_an\_older\_version\_is\_refused(self) -> None:

&#x20;       client = new\_client()

&#x20;       client.post("/reservations", json=MAYA)

&#x20;       edit\_request(client, "late checkout", {})



&#x20;       stale = edit\_request(client, "early check-in", {})  # read before the late checkout was saved



&#x20;       self.assertEqual(409, stale.status\_code)

&#x20;       self.assertEqual("VersionStale", stale.json()\["title"])



&#x20;   def test\_two\_edits\_that\_never\_saw\_each\_other\_are\_both\_kept(self) -> None:

&#x20;       app, store = new\_app()

&#x20;       client = TestClient(app)

&#x20;       client.post("/reservations", json=MAYA)

&#x20;       edit\_request(client, "late checkout", {})  # machine A: now {"A": 1}



&#x20;       clash = edit\_request(client, "extra bed", {"B": 1})  # the tablet, machine B, offline



&#x20;       self.assertEqual(409, clash.status\_code)

&#x20;       self.assertEqual("EditClash", clash.json()\["title"])

&#x20;       self.assertEqual(\[("R101", "late checkout", {"A": 1}, "extra bed", {"B": 1})], store.clashes)

&#x20;       self.assertEqual("late checkout", client.get("/reservations/R101").json()\["specialRequest"])



if \_\_name\_\_ == "\_\_main\_\_":

&#x20;   unittest.main()

Completed example: the three edits

curl.exe, from the hotel-booking folder

Copy output

curl.exe -i -X PUT http://localhost:5080/reservations/R101/special-request -H "Content-Type: application/json" --data "@docs/requests/maya-late-checkout.json"

HTTP/1.1 200 OK



{"id":"R101","specialRequest":"late checkout","version":{"A":1}}



curl.exe -i -X PUT http://localhost:5080/reservations/R101/special-request -H "Content-Type: application/json" --data "@docs/requests/maya-early-check-in.json"

HTTP/1.1 409 Conflict



{"title":"VersionStale","status":409,"detail":"Your copy is older than the reservation's: read it again, then make your change."}



curl.exe -i -X PUT http://localhost:5080/reservations/R101/special-request -H "Content-Type: application/json" --data "@docs/requests/front-desk-extra-bed.json"

HTTP/1.1 409 Conflict



{"title":"EditClash","status":409,"detail":"This change and the reservation's were made without seeing each other. Both are kept; the front desk will decide."}

Completed example: both kept

curl.exe and psql

Copy output

curl.exe -s http://localhost:5080/reservations/R101

{"id":"R101","room":"R7","checkIn":"2026-11-12","checkOut":"2026-11-14","status":"Confirmed","specialRequest":"late checkout","version":{"A":1}}



\-- the hotel database

SELECT reservation\_id, kept\_request, kept\_version, other\_request, other\_version FROM clashes;

&#x20;reservation\_id | kept\_request  | kept\_version | other\_request | other\_version

\----------------+---------------+--------------+---------------+---------------

&#x20;R101           | late checkout | {"A": 1}     | extra bed     | {"B": 1}

(1 row)

Completed example: docs/clash-report.md

docs/clash-report.md

Copy code

\# A clash, reported



| Edit | Based on | Stored then | Answer |

|---|---|---|---|

| Maya's phone: late checkout | {} | {} | 200, version {"A":1} |

| Maya's phone: early check-in | {} | {"A":1} | 409 VersionStale: older |

| The tablet: extra bed | {"B":1} | {"A":1} | 409 EditClash: kept both |



R101 still says "late checkout"; the clashes table holds both requests for the front desk.



With a timestamp instead, the tablet's clock - 200 ms fast - would have won, and the late checkout would

have disappeared without an error or a log line.

The same two edits, decided by a clock instead - worked out, not observed

The tablet's clock running 200 ms fast is the lecture's Tashkent machine. Last write wins would have kept the extra bed and dropped the late checkout without a word.



Edit	Stamped	Kept

Maya's late checkout, machine A	10:00:00.04 (A's clock is right)	late checkout

The tablet's extra bed, machine B	10:00:00.20 (B's clock runs 200 ms fast)	extra bed

Last write wins keeps	the larger stamp: .20	"extra bed" - and "late checkout" is gone, with no error and no log line

Your turn · a clash you can see

Each test first, then the code.



Add special\_request, version and the clashes table to db/init.sql. Recreate the databases so the scripts run: docker compose down -v, then docker compose up -d --wait.

Add the four version tests and the three API tests. Run your checks: they fail.

Add compare and advance, the edit in BookingService, the store's three methods and the PUT endpoint. Run your checks: 48 green (Python: 45 tests, then "Contracts: 3 kept").

Start the app and book docs/requests/maya-r7.json (R101).

Send the three edit files with curl.exe, in order: 200, 409 VersionStale, 409 EditClash.

Read R101 and the clashes table, as above.

Create docs/clash-report.md with the table of the three edits, and what a timestamp would have kept.

When you finish, you have: Version vectors on the special request, a clash kept for the front desk, 48 green checks and docs/clash-report.md.

Step 6 · The decision record

Five jobs, and for each one where it is decided: inside one database, or across systems that each commit on their own.



The hotel's jobs, decided

Job	Decided	Why there

A room is never sold twice	Inside one database	The exclusion constraint. Nothing in four lectures improves on it.

A booking and its deposit	A saga	The card company commits on its own and will not hold a transaction open.

The confirmation email	The outbox	The fact "an email is owed" has to be as durable as the booking.

A cancel	Inside one database	One status change; the deposit is not given back.

The special request	Version vectors	The tablet works offline, so a clash must be noticed, never guessed.

Completed example: ADR-008

docs/adr-008-sagas-and-one-database.md

Copy code

\# ADR-008: which of the hotel's jobs are sagas, and which stay inside one database



\## Status



Accepted - P12c. Supersedes ADR-007.



\## Context



From P12c the guests' money is with a card company: another company's system, which commits every

charge and refund at once and offers exactly two calls, each carrying a request id the hotel makes. It

will never hold a transaction open for the hotel, so ADR-007's two-phase commit cannot include it.

Step 1 also showed a confirmation email lost for good: the app died after the booking committed, and

the queue that owed the email lived only in memory.



\## Decision



| Job | Decided | How |

|---|---|---|

| A room is never sold twice | Inside one database | The exclusion constraint. A Pending reservation holds the room too. |

| A booking and its deposit | A saga | Hold (Pending), charge `c-R<n>`, confirm; progress in `saga\_runs`. |

| The confirmation email | The outbox | A row in the confirmation's own transaction; relay, broker, email service. |

| A cancel | Inside one database | The status changes; the deposit is not given back (ADR-007's rule, kept). |

| The guest's special request | Version vectors | One counter per machine; a clash is kept, never decided by a clock. |



\- The saga is orchestrated by the app. Each step commits on its own system at once, and its state is

&#x20; written in the same hotel transaction as the step's own change, compare-and-set first. A request id is

&#x20; made once per step and sent unchanged on every retry; the card company answers a request id it has

&#x20; seen from its own record.

\- When a later step is refused, the transaction that decides "not booked" also lets the room go and frees

&#x20; the Idempotency-Key. Only the money waits: the refund `r-R<n>` follows, and the run ends

&#x20; `compensated`, or `stuck` when the card company refuses it.

\- A run nobody is driving - `stuck`, or left halfway - is listed by one query, the in-tray, which somebody

&#x20; reads every day: `SELECT \* FROM saga\_runs WHERE state NOT IN ('done', 'compensated')`.

\- When the app starts, before it takes a request, it drives every unfinished run on from its state.

\- The relay publishes a note before it marks it sent; the email service skips a note id it has recorded.

&#x20; Every note is recorded once, by its id, although one may be delivered twice. The email itself goes out

&#x20; twice only if its record does not commit after it was sent - the service stops, or the database fails,

&#x20; in between.



\## Consequences



\- A booking is visibly half-made while its saga runs: Pending in the database, and held. Every query that

&#x20; asks "is this room free?" has to count Pending - the database does not know what it means.

\- A guest's statement can show a charge and a refund for a booking that was never confirmed.

\- A stuck run needs a person: the money is owed and nothing automatic will pay it.

\- Recovery happens only when the app starts, however long it was down; a refund the card company could

&#x20; not be reached for waits until then. A real orchestrator would also retry on a timer.

\- The outbox and emails tables grow with every booking, and nothing here deletes from them. An emails row

&#x20; must outlive every repeat of its note: delete it too early and the duplicate emails come back.

\- The broker is a second Redis written to disk on every note: a booking's email can wait for it, the

&#x20; booking does not.

\- HOTEL\_QUEUE\_CAPACITY and HOTEL\_WORKERS are no longer read: the queue in memory they sized is gone. The

&#x20; four notification counters on GET /stats stay 0.

\- Contract 1.6.0 changes what clients see: a repeat sent while its booking is still being made answers

&#x20; 409 BookingInProgress, where P11 waited and answered 201; 402, 409 and 503 leave a Cancelled

&#x20; reservation; 409 and 503 can leave a charge and a refund; Cancelled also means never confirmed;

&#x20; notificationFailed is always false.



\## Rejected



\- Two-phase commit with the card company: it does not speak `PREPARE TRANSACTION`, and would not let

&#x20; the hotel hold its locks if it did.

\- A choreographed saga, each module reacting to the last one's event: nobody would own the question

&#x20; "is this booking finished?", and the hotel's booking is a process with a name and an in-tray.

\- Keeping the confirmation in a queue in memory: an email is owed only as long as the process lives.

\- Last-write-wins on the special request: a clock would keep one edit and drop the other without a word.

Your turn · write ADR-008

Create docs/adr-008-sagas-and-one-database.md with Status, Context, Decision, Consequences and Rejected, in your own words.

In docs/adr-007-two-phase-commit.md, change the Status to: Superseded by ADR-008.

Under # P12c design notes in docs/design-notes.md, write one line: which job you would move inside one database if the hotel could keep its own money.

When you finish, you have: ADR-008, ADR-007 marked superseded, and one line of design notes.

Check your project and see what comes next

Your hotel-booking folder now finishes a booking across systems it does not control, and tells a stale copy from a real clash.



The finished folder

hotel-booking, end of P12c

Copy output

C#

Python

Java

Go

JavaScript

Dart

hotel-booking/   end of P12c

├── db/

│   ├── init.sql   CHANGED: outbox, emails, saga\_runs, clashes

│   ├── payments.sql   CHANGED: the card company

│   └── pg\_hba.conf

├── docs/

│   ├── requests/

│   │   ├── ali-r7.json

│   │   ├── front-desk-extra-bed.json   NEW: Step 5

│   │   ├── maya-early-check-in.json   NEW: Step 5

│   │   ├── maya-late-checkout.json   NEW: Step 5

│   │   ├── maya-r7.json

│   │   ├── maya-r8.json

│   │   ├── nora-r7.json

│   │   ├── nora-r8.json

│   │   ├── omar-r7.json

│   │   └── omar-r8.json

│   ├── adr-001-modular-monolith.md

│   ├── adr-002-cache-availability.md

│   ├── adr-003-booking-concurrency.md

│   ├── adr-004-notification-concurrency.md

│   ├── adr-005-idempotent-booking.md

│   ├── adr-006-read-replica.md

│   ├── adr-007-two-phase-commit.md   CHANGED: superseded

│   ├── adr-008-sagas-and-one-database.md   NEW: Step 6

│   ├── api-check.md

│   ├── cache-experiment.md

│   ├── capacity.md

│   ├── clash-report.md   NEW: Step 5

│   ├── contexts.md

│   ├── design-notes.md

│   ├── diagrams.drawio

│   ├── interleaving.md

│   ├── l04-notes.md

│   ├── openapi.yaml   CHANGED: 1.6.0

│   ├── outbox-trace.md   NEW: Steps 1 and 2

│   ├── quality-scenarios.md

│   ├── queue-trace.md

│   ├── replica-lag.md

│   ├── requirements.md

│   ├── saga-trace.md   NEW: Steps 3 and 4

│   ├── two-databases.md

│   └── two-phase-cost.md

├── hotel\_booking/

│   ├── notifications/

│   │   ├── \_\_init\_\_.py

│   │   ├── broker.py   NEW

│   │   ├── email\_service.py   NEW

│   │   ├── internal.py

│   │   └── outbox.py   NEW

│   ├── payments/

│   │   ├── \_\_init\_\_.py   CHANGED: the card company: charge and refund

│   │   └── internal.py   CHANGED: the card company, given

│   ├── reservations/

│   │   ├── \_\_init\_\_.py   CHANGED: exports

│   │   ├── booking.py   CHANGED: hold, confirm, release; the edit

│   │   ├── domain.py   CHANGED: Pending

│   │   ├── idempotency.py   CHANGED: release\_for

│   │   ├── internal.py   CHANGED: Pending, the special request

│   │   └── versions.py   NEW

│   ├── rooms/

│   │   ├── \_\_init\_\_.py   CHANGED: exports FrontDesk

│   │   ├── catalog.py   CHANGED: the FrontDesk contract

│   │   └── internal.py   CHANGED: the front desk

│   ├── \_\_init\_\_.py

│   ├── api\_cache.py

│   ├── api\_reads.py

│   ├── api\_retry.py

│   ├── api\_saga.py   NEW

│   └── api.py   CHANGED: POST runs the saga; PUT special request

├── tools/

│   ├── burst.py   CHANGED: no queue to measure

│   ├── measure.py

│   └── race\_http.py

├── docker-compose.yml   CHANGED: the broker

├── main.py   CHANGED: relay, email service, saga, recovery

├── pyproject.toml   CHANGED: the new files are internal

├── requirements.txt

├── test\_api.py   CHANGED: the saga in memory, Step 5

├── test\_booking\_service.py   CHANGED: books through the saga

├── test\_outbox.py   NEW

├── test\_saga.py   NEW

└── test\_versions.py   NEW

Check before you leave

Check	How

48 green checks	Your test command (Python: 45 tests and "Contracts: 3 kept").

No email owed by nobody	SELECT count(\*) FROM outbox WHERE NOT sent is 0, and every note is in emails once.

No booking held by nobody	The in-tray lists only the runs you left stuck on purpose.

Money adds up	Each guest's balance is 500 (Ali 100), minus the charges, plus the refunds.

The notes	docs/outbox-trace.md, docs/saga-trace.md, docs/clash-report.md, ADR-008.

What comes next

This was the last practice of L06. Four lectures added a safe retry, a copy of the data, two-phase commit, and today an outbox, a saga and version vectors - and every one of them cost something one database gave for free.



P13 asks the question all of that was leading to: when are separate services worth that price? Keep this folder - P13 starts from it.



