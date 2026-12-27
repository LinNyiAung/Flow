"""The daily local jobs ask who has nothing to do (local_jobs.LocalJob.nothing_to_do) before they run anybody:
test_calendar_dates runs this as its section `quiet`.

The proof is a comparison. The same crowd is made twice: people on both sides of the date line, each with one thing that
is just inside or just outside what a job looks for (every edge day of the goal, budget, payment and repeat windows,
notices they had already, alerts recorded already, a member of a family whose book has the thing), and people with random
books. For one crowd every handler runs for everybody, for the other only for those the question leaves over; what both
crowds have afterwards (notices, budgets, entries, repeats, alerts) must be the same. Then once more with changed admin
settings. A case also says whether its person must reach the handler (True), must not (False), or may (None: the question
leaves what it isn't sure of to the handler).
"""
import dataclasses
import json
import random
import uuid
from collections import Counter
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

GOAL, ENDING, PAYMENT, UNUSUAL = "goal_deadline_reminders", "budget_ending_reminders", "payment_reminders", "unusual_spending"
ACTIVE, ROLL, REPEAT = "budget_now_active", "budget_rollovers", "recurring_transactions"
JOBS = (GOAL, ENDING, PAYMENT, UNUSUAL, ROLL, ACTIVE, REPEAT)
PERSON_JOBS = (GOAL, ENDING, PAYMENT, UNUSUAL)
DAY = timedelta(days=1)


class Crowd:
    """One copy of the crowd. Ids are `<prefix><label>...`, so the copies differ only by the prefix."""

    def __init__(self, db, prefix, now):
        self.db, self.prefix, self.now = db, prefix, now
        self.people, self.books, self.families = [], [], []
        self.expect = []  # (job, subject id, whether the handler must run)
        cats = db.sql("SELECT s.id, s.parent_id FROM categories s WHERE s.parent_id IS NOT NULL AND s.type = 'outflow' "
                      "AND NOT s.hidden ORDER BY s.parent_id, s.id")
        self.sub, self.main = cats[0]["id"], cats[0]["parent_id"]
        self.other = next(c["id"] for c in cats if c["parent_id"] != self.main)
        self.n = 0

    def id(self, what):
        self.n += 1
        return f"{self.prefix}{what}-{self.n}"

    # ---- people and what they have
    def hold(self, ids):
        """No tick of the stub server touches these: their days are recorded as done for every job (the runs here have
        job ids of their own). ids: {"person" or "book": id}."""
        import local_jobs
        pairs = [(job.id, ids[job.subject]) for job in local_jobs.LOCAL_JOBS if job.subject in ids]
        self.db.sql("INSERT INTO local_job_runs (job, subject_id, local_date, done_at) SELECT j, s, d::date, now() "
                    "FROM unnest(%s::text[], %s::text[]) x(j, s), "
                    "generate_series(%s::date - 2, %s::date + 2, interval '1 day') d",
                    [j for j, _ in pairs], [s for _, s in pairs], self.now.date(), self.now.date())

    def person(self, label, zone):
        """A person with a personal book and an account: (person id, book id)."""
        pid, book = f"{self.prefix}{label}", f"{self.prefix}{label}-book"
        self.db.sql("INSERT INTO users (id, name, email, password, is_verified, timezone) VALUES (%s, 'Q', %s, 'x', true, %s)",
                    pid, f"{pid}@example.com".lower(), zone)
        self.hold({"person": pid, "book": book})
        self.db.sql("INSERT INTO books (id, kind, person_id) VALUES (%s, 'personal', %s)", book, pid)
        self.db.sql("INSERT INTO accounts (id, book_id, kind, name, currency) VALUES (%s, %s, 'cash', 'Cash', 'usd')",
                    f"{book}-acc", book)
        self.people.append(pid)
        self.books.append(book)
        return pid, book

    def family(self, label, owner, members=(), former=()):
        """A family with these people; its book id."""
        fid, book = f"{self.prefix}{label}", f"{self.prefix}{label}-book"
        self.families.append(fid)
        self.db.sql("INSERT INTO families (id, name) VALUES (%s, 'Q')", fid)
        for who, role, status in [(owner, "owner", "active"), *((m, "member", "active") for m in members),
                                  *((m, "member", "former") for m in former)]:
            self.db.sql("INSERT INTO family_members (id, family_id, user_id, display_name, kind, role, status) "
                        "VALUES (%s, %s, %s, 'Q', 'account', %s, %s)", f"{fid}-{who}", fid, who, role, status)
        self.hold({"book": book})
        self.db.sql("INSERT INTO books (id, kind, family_id) VALUES (%s, 'family', %s)", book, fid)
        self.db.sql("INSERT INTO accounts (id, book_id, kind, name, currency) VALUES (%s, %s, 'family_wallet', 'Wallet', 'usd')",
                    f"{book}-acc", book)
        self.books.append(book)
        return book

    def goal(self, book, target, status="active"):
        gid = self.id("goal")
        self.db.sql("INSERT INTO goals (id, book_id, name, goal_type, status, target_amount, currency, target_date) "
                    "VALUES (%s, %s, 'Trip', 'savings', %s, 1000, 'usd', %s)", gid, book, status, target)
        return gid

    def notice(self, person, kind, ago=timedelta(days=3), **columns):
        columns = {"id": self.id("notice"), "user_id": person, "type": kind, "created_at": self.now - ago, **columns}
        self.db.sql(f"INSERT INTO notifications ({', '.join(columns)}) VALUES ({', '.join(['%s'] * len(columns))})",
                    *columns.values())

    def budget(self, book, start, end, limit=1000, line=None, total=1000, name="Food", **columns):
        bid = self.id("budget")
        columns = {"id": bid, "book_id": book, "name": name, "period": "custom", "currency": "usd", "start_date": start,
                   "end_date": end, "total_budget": total, "started_notified": True, **columns}
        self.db.sql(f"INSERT INTO budgets ({', '.join(columns)}) VALUES ({', '.join(['%s'] * len(columns))})",
                    *columns.values())
        self.db.sql("INSERT INTO budget_allocations (budget_id, position, category_id, allocated_amount) "
                    "VALUES (%s, 0, %s, %s)", bid, line or self.main, limit)
        return bid

    def spend(self, book, at, amount, description=None, category=None, kind="outflow"):
        self.db.sql("INSERT INTO transactions (id, book_id, type, category_id, amount, currency, date, description, account_id) "
                    "VALUES (%s, %s, %s, %s, %s, 'usd', %s, %s, %s)", self.id("tx"), book, kind, category or self.sub,
                    amount, at, description, f"{book}-acc")

    def repeat(self, book, last, start=None, frequency="daily", status="active", **columns):
        columns = {"id": self.id("repeat"), "book_id": book, "type": "outflow", "category_id": self.sub, "amount": 5,
                   "currency": "usd", "account_id": f"{book}-acc", "description": "Rent", "frequency": frequency,
                   "starts_at": datetime.combine(start or last - 60 * DAY, time(9, 30)), "last_created_date": last,
                   "status": status, **columns}
        self.db.sql(f"INSERT INTO repeats ({', '.join(columns)}) VALUES ({', '.join(['%s'] * len(columns))})",
                    *columns.values())
        return columns["id"]

    # ---- the cases
    def case(self, label, zone, job, must):
        pid, book = self.person(label, zone)
        self.expect.append((job, pid if job in PERSON_JOBS else book, must))
        return pid, book

    def fill(self):
        """Make the whole crowd (in one transaction: quicker, and nobody sees half of it)."""
        with self.db._pg.transaction():
            self._fill()

    def _fill(self):
        for tag, zone in (("east", "Pacific/Kiritimati"), ("west", "Etc/GMT+12")):  # never on the same day
            wall = self.now.astimezone(ZoneInfo(zone)).replace(tzinfo=None)
            self.goals(tag, zone, wall.date())
            self.endings(tag, zone, wall.date())
            self.payments(tag, zone, wall)
            self.weeks(tag, zone, wall)
            self.actives(tag, zone, wall.date())
            self.rollovers(tag, zone, wall.date())
            self.repeats(tag, zone, wall.date())
        self.families_with()
        self.random_books()

    def goals(self, tag, zone, today):
        for left in (-1, 0, 1, 2, 3, 4, 7, 8, 13, 14, 15):
            _, book = self.case(f"{tag}-goal-in-{left}", zone, GOAL, 1 <= left <= 14)
            self.goal(book, today + left * DAY)
        _, book = self.case(f"{tag}-goal-achieved", zone, GOAL, False)
        self.goal(book, today + 3 * DAY, "achieved")
        _, book = self.case(f"{tag}-goal-no-date", zone, GOAL, False)
        self.goal(book, None)
        # had: this goal's reminder for (threshold, target date), this long ago
        for label, left, threshold, target, ago, must in (
                ("had", 7, 7, 7, 3 * DAY, False), ("had-earlier", 7, 14, 7, 3 * DAY, True),
                ("had-other-date", 7, 7, 6, 3 * DAY, True), ("had-just-now", 7, 14, 7, timedelta(hours=2), None)):
            pid, book = self.case(f"{tag}-goal-{label}", zone, GOAL, must)
            self.notice(pid, "goal_approaching_date", ago, goal_id=self.goal(book, today + left * DAY),
                        reminder_threshold=threshold, reminder_target_date=today + target * DAY)
        pid, book = self.case(f"{tag}-goal-one-of-two", zone, GOAL, True)
        self.goal(book, today + 5 * DAY)
        self.notice(pid, "goal_approaching_date", goal_id=self.goal(book, today + 5 * DAY), reminder_threshold=7,
                    reminder_target_date=today + 5 * DAY)

    def endings(self, tag, zone, today):
        for left in (-1, 0, 1, 2, 3, 4):
            _, book = self.case(f"{tag}-ends-in-{left}", zone, ENDING, 0 <= left <= 3)
            self.budget(book, today - 9 * DAY, today + left * DAY)
        for label, start, must in (("today", 0, True), ("tomorrow", 1, False)):
            _, book = self.case(f"{tag}-ends-starts-{label}", zone, ENDING, must)
            self.budget(book, today + start * DAY, today + 2 * DAY)
        for label, kind, must in (("told", "budget_ending_soon", False), ("told-other", "budget_started", True)):
            pid, book = self.case(f"{tag}-ends-{label}", zone, ENDING, must)
            self.notice(pid, kind, 9 * DAY, budget_id=self.budget(book, today - 9 * DAY, today + DAY))

    def payments(self, tag, zone, wall):
        def payer(label, must, days_ago, names=("Netflix",), others=12, **kw):
            """A payment made these days ago (each named in turn), among `others` other expenses."""
            pid, book = self.case(f"{tag}-pay-{label}", zone, PAYMENT, must)
            for i, ago in enumerate(days_ago):
                self.spend(book, wall - timedelta(days=ago, hours=1), 15, names[i % len(names)], **kw)
            for i in range(others):
                self.spend(book, wall - timedelta(days=3 + i, hours=2), 4, f"thing {i}")
            return pid, book
        for last in (24, 25, 26, 27, 28, 29, 30):  # the last one, 30 days after the one before: due in 6 .. 0 days
            payer(f"last-{last}", True if 26 <= last <= 28 else None if last == 25 else False, (last + 30, last))
        for every in (26, 27, 28, 32, 33, 34):
            payer(f"every-{every}", {28: True, 32: True, 26: False, 34: False}.get(every), (every - 3 + every, every - 3))
        payer("three", True, (87, 57, 27))
        payer("uneven", True, (88, 62, 27))  # 26 and 35 days: 30.5 on average
        payer("uneven-out", False, (70, 62, 27))
        payer("once", False, (27,))
        payer("paid-again", False, (57, 27, 1))
        payer("too-few", False, (57, 27), others=7)
        payer("just-enough", True, (57, 27), others=8)
        payer("spelling", True, (57, 27), ("Netflix", " NETFLIX\t"))
        payer("myanmar", True, (57, 27), ("အိမ်လခ", "အိမ်လခ "))
        payer("mixed", True, (57, 27), ("WiFi ဖုန်းဘေလ် 📶", "wifi ဖုန်းဘေလ် 📶"))
        payer("accents", True, (57, 27), ("CAFÉ Élan", "café élan"))
        payer("wide-space", True, (57, 27), ("Gym", "Gym\u00a0"))
        payer("accents-apart", None, (57, 27, 1), ("ÉCOLE", "ÉCOLE", "école"))
        payer("no-words", True, (57, 27), (None, "  "), category=self.other)
        payer("vague", None, (57, 27), ("payment",))
        payer("income", False, (57, 27), kind="inflow")
        pid, _ = payer("reminded", None, (57, 27))
        self.notice(pid, "payment_reminder", 2 * DAY, label="netflix", currency="usd")
        _, book = payer("oldest-drops", None, (57, 26))  # the oldest leaves the 90 days in half an hour
        self.spend(book, wall - 90 * DAY + timedelta(minutes=30), 15, "Netflix")
        _, book = payer("oldest-gone", True, (57, 27))
        self.spend(book, wall - 90 * DAY - timedelta(hours=3), 15, "Netflix")

    def weeks(self, tag, zone, wall):
        def spender(label, must, this_week, before=(100, 100, 100, 100, 100), at=2, category=None):
            """This much this week, after these entries in the four weeks before."""
            pid, book = self.case(f"{tag}-week-{label}", zone, UNUSUAL, must)
            for i, amount in enumerate(before):
                self.spend(book, wall - timedelta(days=9 + 5 * i), amount)
            self.spend(book, wall - timedelta(days=at), this_week, category=category)
            return pid, book
        usual = 125  # a week: 500 in four; unusual from over 187.50 and over 50 more
        for amount, must in ((100, False), (187, False), (187.5, None), (187.52, True), (500, True)):
            spender(f"{amount}", must, amount)
        spender("small", False, 50, (5, 5, 5, 5, 5))
        spender("small-bar", None, 56.25, (5, 5, 5, 5, 5))
        spender("small-over", True, 56.3, (5, 5, 5, 5, 5))
        spender("four-entries", False, 900, (100,) * 4)
        spender("other-category", False, 900, category=self.other)
        spender("later-today", None, 900, at=-0.02)
        spender("in-two-days", False, 900, at=-2)
        _, book = spender("leaving-the-week", None, 10)  # what was in the week at the question may be before it at the run
        self.spend(book, wall - timedelta(days=7) + timedelta(minutes=30), 200)
        pid, _ = spender("told", None, 4 * usual)
        self.notice(pid, "unusual_spending", 2 * DAY, category_id=self.main, currency="usd")

    def actives(self, tag, zone, today):
        for start in (-3, -2, 0, 1):
            _, book = self.case(f"{tag}-starts-{start}", zone, ACTIVE, -2 <= start <= 0)
            self.budget(book, today + start * DAY, today + 20 * DAY, started_notified=False)
        _, book = self.case(f"{tag}-starts-over", zone, ACTIVE, False)
        self.budget(book, today - 2 * DAY, today - DAY, started_notified=False)
        pid, book = self.case(f"{tag}-starts-told", zone, ACTIVE, True)  # only flagged: the notice is there
        self.notice(pid, "budget_now_active", budget_id=self.budget(book, today, today + DAY, started_notified=False))

        def spent(label, must, amount, recorded=(), first=-5, last=5, **kw):
            _, book = self.case(f"{tag}-alert-{label}", zone, ACTIVE, must)
            bid = self.budget(book, today + first * DAY, today + last * DAY, **kw)
            self.spend(book, datetime.combine(today + (first + last) // 2 * DAY, time(10)), amount)
            for line, level in recorded:
                self.db.sql("INSERT INTO budget_alerts (budget_id, line, level) VALUES (%s, %s, %s)", bid, line, level)
        line, whole = self.main, ""
        spent("79", False, 79.99, limit=100)
        spent("80", True, 80, limit=100)
        spent("80-sent", False, 80, [(line, 80)], limit=100)
        spent("100-80-sent", True, 100, [(line, 80)], limit=100)
        spent("100-sent", False, 100, [(line, 80), (line, 100)], limit=100)
        spent("100-no-80", True, 100, [(line, 100)], limit=100)  # nothing is sent, but the 80 is recorded
        spent("whole", True, 80, limit=1000, total=100)
        spent("whole-sent", False, 80, [(whole, 80)], limit=1000, total=100)
        spent("line-sent-whole-not", True, 90, [(line, 80)], limit=100, total=100)
        spent("no-limit", False, 80, limit=0)
        spent("last-day", True, 90, limit=100, first=-6, last=0)
        spent("finished", False, 90, limit=100, first=-6, last=-1)
        spent("not-yet", False, 90, limit=100, first=1, last=5)

    def rollovers(self, tag, zone, today):
        def finished(label, must, end=-1, name="Food", **kw):
            pid, book = self.case(f"{tag}-roll-{label}", zone, ROLL, must)
            return book, self.budget(book, today + (end - 6) * DAY, today + end * DAY, name=name,
                                     **{"auto_create_enabled": True, **kw})
        finished("yesterday", True)
        finished("today", False, end=0)
        finished("long-ago", True, end=-40)
        finished("off", False, auto_create_enabled=False)
        finished("claimed", None, auto_create_claimed_at=self.now - timedelta(minutes=1))
        finished("stale-claim", True, auto_create_claimed_at=self.now - timedelta(minutes=11))
        book, bid = finished("done", False)
        self.budget(book, today, today + 6 * DAY, auto_create_enabled=True, parent_budget_id=bid)
        book, bid = finished("same-name", None)
        self.budget(book, today, today + 6 * DAY)
        book, bid = finished("second", True, end=-8)  # its next one is over too
        self.budget(book, today - 7 * DAY, today - DAY, auto_create_enabled=True, parent_budget_id=bid)

    def repeats(self, tag, zone, today):
        def repeating(label, must, last, **kw):
            _, book = self.case(f"{tag}-repeat-{label}", zone, REPEAT, must)
            self.repeat(book, today + last * DAY, **kw)
        repeating("daily-today", False, 0)
        repeating("daily-yesterday", True, -1)
        repeating("daily-behind", True, -40)
        week = {"frequency": "weekly", "day_of_week": today.weekday()}
        repeating("weekly-due", True, -7, **week)
        repeating("weekly-done", False, 0, **week)
        repeating("weekly-tomorrow", False, -6, frequency="weekly", day_of_week=(today + DAY).weekday())
        due, tomorrow = today - 31 * DAY, today + DAY
        repeating("monthly-due", True, (due - today).days, frequency="monthly", day_of_month=today.day)
        repeating("monthly-done", False, 0, frequency="monthly", day_of_month=today.day)
        repeating("monthly-tomorrow", False, -20, frequency="monthly", day_of_month=tomorrow.day)
        repeating("yearly-due", True, -300, frequency="annually", month=today.month, day_of_year=today.day)
        repeating("yearly-tomorrow", False, -300, frequency="annually", month=tomorrow.month, day_of_year=tomorrow.day)
        repeating("ends-today", True, 0, end_date=today)  # nothing more to make: it is marked ended
        repeating("ends-today-due", True, -1, end_date=today)
        repeating("ends-tomorrow", False, 0, end_date=tomorrow)
        repeating("ends-before-next", True, -3, frequency="weekly", day_of_week=tomorrow.weekday(), end_date=today)
        repeating("stopped", False, -5, status="stopped")
        repeating("odd", None, -7, frequency="weekly", day_of_week=9)  # a row no schedule accepts
        _, book = self.case(f"{tag}-repeat-one-of-two", zone, REPEAT, True)
        self.repeat(book, today)
        self.repeat(book, today - DAY)

    def families_with(self):
        """Families whose owner and member are never on the same day: the member's reminders come from the family's book,
        on the member's own day; a book's jobs run on the owner's."""
        east, west = "Pacific/Kiritimati", "Etc/GMT+12"
        days = {z: self.now.astimezone(ZoneInfo(z)).date() for z in (east, west)}
        for label, owner_zone, member_zone in (("east", east, west), ("west", west, east)):
            for job, inside, make in (
                    (GOAL, (1, 14), lambda book, day: self.goal(book, day)),
                    (ENDING, (0, 3), lambda book, day: self.budget(book, min(days.values()) - 9 * DAY, day))):
                for edge in inside:
                    # the edge on the member's day: a day or two outside or further inside on the owner's
                    owner, _ = self.person(f"fam-{label}-{job}-{edge}-owner", owner_zone)
                    member, _ = self.person(f"fam-{label}-{job}-{edge}-member", member_zone)
                    left, _ = self.person(f"fam-{label}-{job}-{edge}-left", member_zone)
                    book = self.family(f"fam-{label}-{job}-{edge}", owner, [member], [left])
                    due = days[member_zone] + edge * DAY
                    make(book, due)
                    owners = (due - days[owner_zone]).days
                    self.expect += [(job, member, True), (job, left, False),
                                    (job, owner, inside[0] <= owners <= inside[1])]
            owner, _ = self.person(f"fam-{label}-owner", owner_zone)
            member, _ = self.person(f"fam-{label}-member", member_zone)
            book, today = self.family(f"fam-{label}", owner, [member]), days[owner_zone]
            self.budget(book, today, today + 20 * DAY, started_notified=False, name="New")
            self.budget(book, today - 7 * DAY, today - DAY, auto_create_enabled=True, name="Over")
            self.repeat(book, today - DAY)
            self.expect += [(ACTIVE, book, True), (ROLL, book, True), (REPEAT, book, True)]
            # what a family's book never brings: notices on spending patterns
            for ago in (57, 27, *range(3, 15)):
                self.spend(book, datetime.combine(days[member_zone] - ago * DAY, time(10)), 90, "Netflix")
            self.expect += [(PAYMENT, owner, False), (PAYMENT, member, False), (UNUSUAL, member, False)]

    def random_books(self):
        """People with random books (the same in every copy), whom the questions know nothing about."""
        rng = random.Random(20261227)
        words = ["Netflix", "netflix ", "Rent", "RENT", "ဈေးဖိုး", "Café", "CAFÉ", None, "", "bus", "x", "payment"]
        for i in range(40):
            zone = rng.choice(["Asia/Yangon", "Pacific/Kiritimati", "Etc/GMT+12", "America/New_York"])
            _, book = self.person(f"random-{i}", zone)
            wall = self.now.astimezone(ZoneInfo(zone)).replace(tzinfo=None)
            today = wall.date()
            for _ in range(rng.randrange(8, 30)):
                self.spend(book, wall - timedelta(days=rng.randrange(0, 95), hours=rng.randrange(1, 23)),
                           rng.choice([5, 20, 60, 200]), rng.choice(words), rng.choice([self.sub, self.other]))
            every = rng.randrange(26, 35)
            last = rng.randrange(22, 32)
            for ago in (last, last + every):
                self.spend(book, wall - timedelta(days=ago, hours=1), 15, rng.choice(["Gym", "gym", "GYM "]))
            for _ in range(rng.randrange(3)):
                self.goal(book, today + rng.randrange(-2, 40) * DAY)
            for _ in range(rng.randrange(3)):
                start = today - rng.randrange(0, 9) * DAY
                self.budget(book, start, start + rng.randrange(1, 14) * DAY, limit=rng.choice([50, 100, 400]),
                            line=rng.choice([self.sub, self.other, self.main]), total=rng.choice([60, 150, 500]),
                            started_notified=rng.random() < 0.5, auto_create_enabled=rng.random() < 0.5,
                            name=f"B{self.n}")
            for _ in range(rng.randrange(3)):
                pointer = today - rng.randrange(0, 8) * DAY
                self.repeat(book, pointer, frequency="weekly", day_of_week=rng.randrange(7),
                            end_date=rng.choice([None, None, today + rng.randrange(-1, 9) * DAY]))

    # ---- afterwards
    def outcome(self):
        """What the crowd has now, with the ids that differ between two copies made comparable."""
        def rows(sql, *params):
            text = json.dumps(self.db.sql(sql, *params), default=str, ensure_ascii=False, sort_keys=True)
            return Counter(json.dumps(r, ensure_ascii=False) for r in json.loads(text.replace(self.prefix, "")))
        known = "CASE WHEN {0} LIKE %s THEN {0} ELSE left({0}, 0) || 'new' END"  # an id made by a run is random
        mine = self.prefix + "%"
        return {
            "notices": rows("SELECT user_id, type, title, message, label, category_id, currency, book_id, goal_id, transaction_id, "
                            f"repeat_id, reminder_threshold, reminder_target_date, {known.format('budget_id')} AS budget "
                            "FROM notifications WHERE user_id = ANY(%s)", mine, self.people),
            "budgets": rows(f"SELECT {known.format('id')} AS budget, book_id, name, start_date, end_date, total_budget, "
                            "started_notified, auto_create_enabled, parent_budget_id FROM budgets WHERE book_id = ANY(%s)",
                            mine, self.books),
            "alerts": rows(f"SELECT {known.format('al.budget_id')} AS budget, line, level FROM budget_alerts al JOIN budgets b "
                           "ON b.id = al.budget_id WHERE b.book_id = ANY(%s)", mine, self.books),
            "entries": rows("SELECT id, book_id, date, amount, repeat_id FROM transactions WHERE book_id = ANY(%s)", self.books),
            "repeats": rows("SELECT id, status, stopped_on, last_created_date FROM repeats WHERE book_id = ANY(%s)", self.books),
        }

    def remove(self):
        self.db.sql("DELETE FROM families WHERE id = ANY(%s)", self.families)
        self.db.sql("DELETE FROM users WHERE id = ANY(%s)", self.people)
        self.db.sql("DELETE FROM local_job_runs WHERE subject_id = ANY(%s)", self.people + self.books)


def _days_done(db, crowd):
    return {(r["job"], r["subject_id"]) for r in db.sql(
        "SELECT job, subject_id FROM local_job_runs WHERE job LIKE 'quiet-%%' AND done_at IS NOT NULL AND subject_id = ANY(%s)",
        crowd.people + crowd.books)}


async def _tick(crowd, ask):
    """One tick of the daily jobs for the crowd, each due at any time of the day: (its result, {job: the subjects its
    handler was called for}). ask: whether the jobs ask who has nothing to do."""
    import local_jobs
    import stubenv
    from sql import local_job_runs as runs_db
    stubenv.patch_loaded_modules()
    calls = {job: [] for job in JOBS}
    ours = set(crowd.people + crowd.books)

    def counted(job):
        async def handler(subject_id, today, tz):
            calls[job.id].append(subject_id)
            return await job.handler(subject_id, today, tz)
        return dataclasses.replace(job, id=f"quiet-{job.id}", default_at=time(0, 0), time_key=None, handler=handler,
                                   nothing_to_do=job.nothing_to_do if ask else None)
    jobs = [counted(next(j for j in local_jobs.LOCAL_JOBS if j.id == job)) for job in JOBS]
    people, books = runs_db.person_subjects, runs_db.book_subjects

    async def our_people():
        return [s for s in await people() if s[0] in ours]

    async def our_books():
        return [s for s in await books() if s[0] in ours]
    runs_db.person_subjects, runs_db.book_subjects = our_people, our_books
    try:
        return await local_jobs.run_due_local_jobs(now=crowd.now, jobs=jobs), calls
    finally:
        runs_db.person_subjects, runs_db.book_subjects = people, books


def _compare(db, check, backend_async, what, expect_cases):
    """Make the crowd twice, run the jobs for everybody in one and for those left over in the other, compare."""
    now, tag = datetime.now(UTC), uuid.uuid4().hex[:6]
    everybody, asked = Crowd(db, f"qa{tag}-", now), Crowd(db, f"qb{tag}-", now)
    try:
        everybody.fill()
        asked.fill()
        before = asked.outcome()
        check(everybody.outcome() == before, f"quiet ({what}): both crowds start the same")
        full, all_calls = backend_async(lambda: _tick(everybody, ask=False))
        got, calls = backend_async(lambda: _tick(asked, ask=True))
        subjects = {job: len(asked.people if job in PERSON_JOBS else asked.books) for job in JOBS}
        check(all(len(all_calls[job]) == full[f"quiet-{job}"] == subjects[job] for job in JOBS) and not any(full.failed.values()),
              f"quiet ({what}): without the question every handler runs for everybody", (full, full.failed, subjects))
        check(got == full and not any(got.failed.values()),
              f"quiet ({what}): with it everybody still counts as run", (got, got.failed, full))
        done = _days_done(db, asked)
        check(len(done) == sum(subjects.values()), f"quiet ({what}): and everybody's day is recorded as done",
              (len(done), subjects))
        want, have = everybody.outcome(), asked.outcome()
        for part in want:
            check(want[part] == have[part], f"quiet ({what}): the same {part} either way",
                  {"missing": list((want[part] - have[part]).elements())[:4],
                   "extra": list((have[part] - want[part]).elements())[:4]})
        kinds = Counter(json.loads(n)["type"] for n in (have["notices"] - before["notices"]).elements())
        check(set(kinds) >= {"goal_approaching_date", "budget_ending_soon", "payment_reminder", "unusual_spending",
                             "budget_now_active", "budget_threshold", "budget_exceeded", "budget_auto_created",
                             "recurring_transaction_created", "recurring_transaction_ended"},
              f"quiet ({what}): the crowd got every kind of notice these jobs send", kinds)
        for job in JOBS:
            called = set(calls[job])
            check(len(called) == len(calls[job]) and 0 < len(called) < subjects[job],
                  f"quiet ({what}): {job} ran for some, once each", (len(calls[job]), subjects[job]))
            if expect_cases:
                must = [(s.replace(asked.prefix, ""), m) for j, s, m in asked.expect if j == job and m is not None
                        and (s in called) != m]
                check(not must, f"quiet ({what}): {job} ran for exactly those it has something for, on every edge day",
                      must)
    finally:
        everybody.remove()
        asked.remove()


def _plain_text(db, check):
    """The descriptions the payment question reads as Python does (sql.transactions._PLAIN_TEXT)."""
    from sql import transactions as transactions_db
    chars = [chr(c) for c in range(1, 0x20000) if not 0xD800 <= c < 0xE000]
    plain = {r["c"] for r in db.sql("SELECT c FROM unnest(%s::text[]) c WHERE c ~ %s", chars, transactions_db._PLAIN_TEXT)}
    odd = [hex(ord(c)) for c in plain if ord(c) > 127 and (c.lower() != c or c.isspace())]
    check(not odd and set(map(chr, range(1, 128))) <= plain and set("ကိုတိုးပွား၊။") <= plain and not plain & set("éÉКИİ\u00a0\u3000"),
          "quiet: a description the payment question trusts has no letters or spaces that Python and Postgres treat apart",
          odd[:10])
    ascii_ = "".join(map(chr, range(1, 128)))
    texts = [a + "A b" + b for a in map(chr, range(1, 128)) for b in " \x1fx"] + [ascii_]
    rows = db.sql("SELECT lower(btrim(x COLLATE \"C\", %s)) AS k, x FROM unnest(%s::text[]) x", transactions_db._ASCII_SPACES, texts)
    check(all(r["k"] == r["x"].lower().strip() for r in rows), "quiet: and its key is the one the reminder uses")


def _failing(db, check, backend_async):
    """A question that can't be asked: nobody of the job is run or recorded, the other jobs go on, the next tick asks."""
    crowd = Crowd(db, f"qf{uuid.uuid4().hex[:6]}-", datetime.now(UTC))
    try:
        today = crowd.now.astimezone(ZoneInfo("Asia/Yangon")).date()
        _, book = crowd.person("one", "Asia/Yangon")
        crowd.person("two", "Asia/Yangon")
        crowd.goal(book, today + 3 * DAY)
        crowd.budget(book, today - DAY, today + DAY)

        async def ticks():
            from sql import goals as goals_db
            real = goals_db.people_to_remind

            async def fails(*a, **k):
                raise RuntimeError("database down")
            goals_db.people_to_remind = fails
            try:
                first = await _tick(crowd, ask=True)
            finally:
                goals_db.people_to_remind = real
            return first, await _tick(crowd, ask=True)
        (first, calls), (second, calls2) = backend_async(ticks)
        check(first.failed[f"quiet-{GOAL}"] == 2 and first[f"quiet-{GOAL}"] == 0 and calls[GOAL] == []
              and first[f"quiet-{ENDING}"] == 2 and calls[ENDING] == [crowd.people[0]]
              and second[f"quiet-{GOAL}"] == 2 and calls2[GOAL] == [crowd.people[0]] and second[f"quiet-{ENDING}"] == 0,
              "quiet: a question that fails runs and records nobody, the other jobs go on, and the next tick asks again",
              (first, first.failed, calls, second, calls2))
    finally:
        crowd.remove()


def _turns(check, backend_async):
    """How many handlers run at once, and that a tick rests after each."""
    import local_jobs
    from sql import local_job_runs as runs_db

    async def go(at_once):
        running, most, rests = [], [], []
        real_claim, real_finish, real_rest = runs_db.claim, runs_db.finish, local_jobs._give_way

        async def handler(subject_id, today, tz):
            import asyncio
            running.append(subject_id)
            most.append(len(running))
            await asyncio.sleep(0.02)
            running.remove(subject_id)

        async def yes(*a):
            return True

        async def rest(since):
            rests.append(since)
            await real_rest(since)
        runs_db.claim, runs_db.finish, local_jobs._give_way = yes, yes, rest
        try:
            job = local_jobs.LocalJob("quiet-turns", time(0, 0), "person", handler, **at_once)
            out = await local_jobs._run_all(job, [(str(i), date(2026, 1, 1), UTC) for i in range(12)])
        finally:
            runs_db.claim, runs_db.finish, local_jobs._give_way = real_claim, real_finish, real_rest
        return out == ["ran"] * 12, max(most), len(rests)
    insights = {j.id: j.at_once for j in local_jobs.INSIGHT_JOBS}
    daily = {j.at_once for j in local_jobs.DAILY_JOBS}
    got = backend_async(lambda: go({})), backend_async(lambda: go({"at_once": 5}))
    check(got == ((True, 2, 12), (True, 5, 12)) and daily == {2} and set(insights.values()) == {5},
          "quiet: a daily job runs two people at a time and an insight job five, resting after each", (got, daily, insights))
    check(all(j.nothing_to_do for j in local_jobs.DAILY_JOBS), "quiet: every daily job asks who has nothing to do")


def run(db, check, backend_async, with_values):
    _plain_text(db, check)
    _turns(check, backend_async)
    _failing(db, check, backend_async)
    _compare(db, check, backend_async, "usual settings", expect_cases=True)
    with with_values({"goal_reminder_days": [30, 5], "budget_ending_soon_days": 1, "unusual_week_multiple": 3,
                      "unusual_week_min_diff": {"usd": 20}}):
        _compare(db, check, backend_async, "changed settings", expect_cases=False)
