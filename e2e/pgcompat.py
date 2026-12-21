"""Test-only adapter: pymongo-style calls on the PostgreSQL tables.

The E2E suites poke the database directly (put a user on a paid plan, insert a legacy
transaction, read an OTP hash, ...). They were written against MongoDB; `get_db()`
returns an object whose attributes are `PgCollection`s accepting the subset of Mongo
calls and operators the suites use, so the suites barely changed in the move. Direct
inserts are mapped to rows with the backend's own sql.docs helpers.
"""
import json
import os
import re
import sys
import uuid
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend"))
from sqlalchemy import bindparam  # noqa: E402
from sqlalchemy.dialects import postgresql  # noqa: E402
from category_defaults import TRANSFER_KEYS  # noqa: E402
from sql import budgets as B  # noqa: E402
from sql import docs as D  # noqa: E402
from sql import tables as T  # noqa: E402

PG_DSN = os.environ.get("E2E_PG_DSN", "postgresql://flow@127.0.0.1:54329/flow_e2e")
TABLES = {"users", "transactions", "goals", "budgets", "notifications", "notification_preferences", "insights",
          "custom_insights", "chat_sessions", "ai_usage", "admins", "admin_action_logs", "feedback", "categories",
          "app_versions", "families", "family_members", "family_invites", "transaction_beneficiaries", "books",
          "user_devices", "accounts", "money_moves"}

# Book data is keyed by book_id (a books.id, never a person's id). Suites written when it was keyed by the person keep
# saying `user_id`: on these tables a `user_id` key, in an insert or a filter, means that person's personal book (created
# when the person has none yet, as get_current_user does). A value that is no person's id (e.g. a family book's id)
# passes through unchanged.
BOOK_DATA = {"transactions", "goals", "budgets", "insights", "custom_insights"}


# Mongo field path -> column, per table (only the non-obvious ones).
_FIELD_MAP = {
    "insights": {f"token_usage.{k}": k for k in ("input_tokens", "output_tokens", "total_tokens")},
}


# A person's plan lives in plan_periods: suites write it with plan_fixture, never through these users fields.
PLAN_FIELDS = ("subscription_type", "subscription_expires_at", "premium_ended_at", "trial_ends_at",
               "trial_reminder_3d_at", "trial_reminder_last_at", "plan_reminder_3d_for", "plan_reminder_last_for",
               "has_claimed_free_trial")


# What a users read carries instead: the person's plan now, from the view user_plan_now (as the server's documents do).
# Filters may use these names too.
DERIVED_PLAN_FIELDS = ("subscription_type", "subscription_expires_at", "trial_ends_at", "has_claimed_free_trial")


def _refuse_plan_fields(table: str, fields) -> None:
    if table == "users":
        for f in fields:
            if f in PLAN_FIELDS:
                raise NotImplementedError(f"users.{f}: write plans with plan_fixture")


class Result:
    def __init__(self, matched=0, modified=0, deleted=0, inserted_id=None, inserted_ids=None):
        self.matched_count, self.modified_count, self.deleted_count = matched, modified, deleted
        self.inserted_id, self.inserted_ids = inserted_id, inserted_ids or []
        self.acknowledged = True


class Cursor(list):
    def sort(self, key, direction=1):
        keys = key if isinstance(key, list) else [(key, direction)]
        for k, d in reversed(keys):
            self[:] = sorted(self, key=lambda doc: (doc.get(k) is None, doc.get(k)), reverse=d == -1)
        return self

    def limit(self, n):
        if n:
            del self[n:]
        return self

    def skip(self, n):
        del self[:n]
        return self

    def to_list(self, *_a, **_k):
        return list(self)


def category_id_for(conn, type_: str, main: str, sub: str, transfer: bool = False) -> str:
    """The id of the sub category named (main, sub) in `type_`: what a suite that writes an entry by names needs now
    that entries store only the id. Prefers a visible category; a name the list doesn't have gets a hidden category
    (like the migration makes), so old-style fixtures with made-up names keep working. A transfer leg gets the built-in
    transfer category of its type."""
    with conn.cursor() as cur:
        if transfer:
            cur.execute("SELECT id FROM categories WHERE key = %s", (TRANSFER_KEYS[type_],))
            return cur.fetchone()[0]
        cur.execute("SELECT id FROM categories WHERE type = %s AND parent_id IS NULL AND lower(name) = lower(%s) "
                    "ORDER BY hidden, position LIMIT 1", (type_, main))
        row = cur.fetchone()
        if row is None:
            cur.execute("SELECT COALESCE(MAX(position) + 1, 0) FROM categories WHERE type = %s AND parent_id IS NULL",
                        (type_,))
            position, main_id = cur.fetchone()[0], str(uuid.uuid4())
            cur.execute("INSERT INTO categories (id, type, parent_id, name, position, hidden) "
                        "VALUES (%s, %s, NULL, %s, %s, true)", (main_id, type_, main, position))
        else:
            main_id = row[0]
        cur.execute("SELECT id FROM categories WHERE parent_id = %s AND lower(name) = lower(%s) "
                    "ORDER BY hidden, position LIMIT 1", (main_id, sub))
        row = cur.fetchone()
        if row is not None:
            return row[0]
        cur.execute("SELECT COALESCE(MAX(position) + 1, 0) FROM categories WHERE parent_id = %s", (main_id,))
        position, sub_id = cur.fetchone()[0], str(uuid.uuid4())
        cur.execute("INSERT INTO categories (id, type, parent_id, name, position, hidden) "
                    "VALUES (%s, %s, %s, %s, %s, true)", (sub_id, type_, main_id, sub, position))
        return sub_id


def has_accounts(conn) -> bool:
    """Is the database at the accounts schema (transactions.account_id)? A suite's migration section downgrades past
    it and writes old-shape rows, so this is asked per write rather than remembered."""
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' "
                    "AND table_name = 'transactions' AND column_name = 'account_id'")
        return cur.fetchone() is not None


def account_id_for(conn, book_id: str, currency: str) -> Optional[str]:
    """The account a new entry in `book_id` and `currency` goes on when it names none, as sql.accounts.default_account
    chooses it (plain SQL: suites don't run the app's async code): a family book's wallet in that currency, else the
    person's last used non-archived account in it, else their first non-archived one by position, else a new "Cash"
    account (the wallet or Cash is made on demand).
    None when `book_id` is no book (the insert then fails on its book_id, as the suite expects)."""
    with conn.cursor() as cur:
        cur.execute("SELECT kind FROM books WHERE id = %s", (book_id,))
        book = cur.fetchone()
        if book is None:
            return None
        if book[0] == "family":
            find = ("SELECT id FROM accounts WHERE book_id = %s AND currency = %s AND kind = 'family_wallet'",
                    (book_id, currency))
            make = ("INSERT INTO accounts (id, book_id, kind, name, currency, position) VALUES (%s, %s, 'family_wallet', "
                    "'Family wallet', %s, (SELECT COALESCE(MAX(position) + 1, 0) FROM accounts WHERE book_id = %s)) "
                    "ON CONFLICT (book_id, currency) WHERE kind = 'family_wallet' DO NOTHING")
        else:
            find = ("SELECT id FROM accounts WHERE book_id = %s AND currency = %s AND archived_at IS NULL "
                    "ORDER BY last_used_at DESC NULLS LAST, position, id LIMIT 1", (book_id, currency))
            make = ("INSERT INTO accounts (id, book_id, kind, name, currency, position) VALUES (%s, %s, 'cash', 'Cash', "
                    "%s, (SELECT COALESCE(MAX(position) + 1, 0) FROM accounts WHERE book_id = %s)) "
                    "ON CONFLICT (book_id, currency, lower(name)) WHERE archived_at IS NULL DO NOTHING")
        cur.execute(*find)
        row = cur.fetchone()
        if row is None:
            cur.execute(make, (str(uuid.uuid4()), book_id, currency, book_id))
            cur.execute(*find)
            row = cur.fetchone()
        return row[0]


class PgCollection:
    def __init__(self, conn, name: str):
        self.conn, self.name = conn, name
        self.table = T.metadata.tables[name]
        self.cols = {c.name: c for c in self.table.columns}
        self.pk = "user_id" if name == "notification_preferences" else "id"
        if name == "users":  # the plan fields come from user_plan_now, never from the old users columns
            self.cols = {k: c for k, c in self.cols.items() if k not in PLAN_FIELDS}
            self.cols.update({f: T.user_plan_now.c[f] for f in DERIVED_PLAN_FIELDS})

    def _source(self) -> sql.Composable:
        """What reads select from: the table, or for users the users row (without the old plan columns) joined with the
        person's plan now, under the name users."""
        if self.name != "users":
            return sql.Identifier(self.name)
        own = [sql.Identifier("u", k) for k in self.cols if k not in DERIVED_PLAN_FIELDS]
        derived = [sql.Identifier("v", f) for f in DERIVED_PLAN_FIELDS]
        return sql.SQL("(SELECT {} FROM users u JOIN user_plan_now v ON v.user_id = u.id) AS users").format(
            sql.SQL(", ").join(own + derived))

    def _targets(self, flt, many: bool) -> Tuple[sql.Composable, List[Any]]:
        """The WHERE condition (and its parameters) of an UPDATE / DELETE: the rows the filter matches, judged on what
        reads see."""
        where, params = self._where(flt)
        key = sql.SQL("id" if self.name == "users" else "ctid")
        return (key + sql.SQL(" IN (SELECT ") + key + sql.SQL(" FROM ") + self._source() + sql.SQL(" WHERE ") + where
                + (sql.SQL("") if many else sql.SQL(" LIMIT 1")) + sql.SQL(")")), params

    # ----------------------------------------------------------- translation
    def _book_of(self, value: Any) -> Any:
        """A person's id -> their personal book id (creating the book when missing); anything else unchanged."""
        if not isinstance(value, str):
            return value
        with self.conn.cursor() as cur:
            cur.execute("SELECT id FROM books WHERE person_id = %s", (value,))
            row = cur.fetchone()
            if row:
                return row[0]
            cur.execute("SELECT 1 FROM users WHERE id = %s", (value,))
            if cur.fetchone() is None:
                return value  # not a person: already a book id (or nothing)
            cur.execute("INSERT INTO books (id, kind, person_id) VALUES (%s, 'personal', %s) "
                        "ON CONFLICT (person_id) WHERE person_id IS NOT NULL DO NOTHING", (str(uuid.uuid4()), value))
            cur.execute("SELECT id FROM books WHERE person_id = %s", (value,))
            return cur.fetchone()[0]

    def _book_cond(self, cond: Any) -> Any:
        """A filter condition on `user_id` (a value, or {$in: [...], $ne: ..., ...}) with the ids as book ids."""
        if isinstance(cond, dict):
            return {op: ([self._book_of(x) for x in v] if isinstance(v, (list, tuple, set)) else self._book_of(v))
                    for op, v in cond.items()}
        return self._book_of(cond)

    def _col(self, field: str) -> str:
        if field == "_id":
            return self.pk
        mapped = _FIELD_MAP.get(self.name, {}).get(field, field)
        if mapped not in self.cols:
            raise KeyError(f"{self.name}: no column for field {field!r}")
        return mapped

    def _value(self, col: str, value: Any) -> Any:
        coltype = self.cols[col].type
        if isinstance(value, (dict, list)) and coltype.__class__.__name__ == "JSONB":
            return Jsonb(value)
        if isinstance(value, float) and coltype.__class__.__name__ == "Numeric":
            return Decimal(str(value))
        return value

    @staticmethod
    def _name_where(field: str, cond: Any) -> Tuple[sql.Composable, List[Any]]:
        """A value, None, or {$in, $nin, $ne} on a category name, as a condition on the joined categories."""
        col = sql.SQL("m.name" if field == "main_category" else "s.name")
        if not isinstance(cond, dict):
            return (col + sql.SQL(" IS NULL"), []) if cond is None else (col + sql.SQL(" = %s"), [cond])
        parts, params = [], []
        for op, v in cond.items():
            if op == "$in":
                parts.append(col + sql.SQL(" = ANY(%s)")); params.append(list(v))
            elif op == "$nin":
                parts.append(sql.SQL("NOT (") + col + sql.SQL(" = ANY(%s))")); params.append(list(v))
            elif op == "$ne":
                parts.append(col + sql.SQL(" IS DISTINCT FROM %s")); params.append(v)
            else:
                raise NotImplementedError(f"transactions.{field}: operator {op}")
        return sql.SQL(" AND ").join(parts), params

    def _where(self, flt: Optional[Dict[str, Any]]) -> Tuple[sql.Composable, List[Any]]:
        if not flt:
            return sql.SQL("TRUE"), []
        parts, params = [], []
        for field, cond in flt.items():
            if field in ("$or", "$and"):
                subs = [self._where(f) for f in cond]
                joiner = sql.SQL(" OR " if field == "$or" else " AND ")
                parts.append(sql.SQL("(") + joiner.join(s for s, _ in subs) + sql.SQL(")"))
                for _, p in subs:
                    params += p
                continue
            if field == "user_id" and self.name in BOOK_DATA:
                field, cond = "book_id", self._book_cond(cond)
            if self.name == "transactions" and field in ("main_category", "sub_category"):
                # entries store only the id: a condition on a name is a condition on the category it points at
                sub_where, sub_params = self._name_where(field, cond)
                parts.append(sql.SQL("category_id IN (SELECT s.id FROM categories s JOIN categories m ON m.id = "
                                     "s.parent_id WHERE ") + sub_where + sql.SQL(")"))
                params += sub_params
                continue
            col = sql.Identifier(self._col(field))
            cname = self._col(field)
            if isinstance(cond, dict) and any(k.startswith("$") for k in cond):
                for op, v in cond.items():
                    if op == "$in":
                        parts.append(col + sql.SQL(" = ANY(%s)")); params.append([self._value(cname, x) for x in v])
                    elif op == "$nin":
                        parts.append(sql.SQL("NOT (") + col + sql.SQL(" = ANY(%s))")); params.append(list(v))
                    elif op in ("$gt", "$gte", "$lt", "$lte"):
                        sym = {"$gt": ">", "$gte": ">=", "$lt": "<", "$lte": "<="}[op]
                        parts.append(col + sql.SQL(f" {sym} %s")); params.append(self._value(cname, v))
                    elif op == "$ne":
                        parts.append(col + sql.SQL(" IS DISTINCT FROM %s")); params.append(self._value(cname, v))
                    elif op == "$exists":
                        parts.append(col + sql.SQL(" IS NOT NULL" if v else " IS NULL"))
                    elif op == "$regex":
                        flags = cond.get("$options", "")
                        parts.append(col + sql.SQL(" ~* %s" if "i" in flags else " ~ %s")); params.append(v)
                    elif op in ("$options", "$type"):
                        continue
                    else:
                        raise NotImplementedError(f"{self.name}: operator {op}")
            elif cond is None:
                parts.append(col + sql.SQL(" IS NULL"))
            else:
                parts.append(col + sql.SQL(" = %s")); params.append(self._value(cname, cond))
        return sql.SQL(" AND ").join(parts), params

    def _category_names(self) -> Dict[str, Tuple[str, str]]:
        """sub category id -> (main name, sub name), for the docs of entries (which store only the id)."""
        with self.conn.cursor() as cur:
            cur.execute("SELECT s.id, m.name, s.name FROM categories s JOIN categories m ON m.id = s.parent_id")
            return {r[0]: (r[1], r[2]) for r in cur.fetchall()}

    def _to_doc(self, row: Dict[str, Any], names: Optional[Dict[str, Tuple[str, str]]] = None) -> Dict[str, Any]:
        if self.name == "transactions":
            doc = D.transaction_doc(row)
            main, sub = (names if names is not None else self._category_names()).get(row["category_id"], (None, None))
            doc["main_category"], doc["sub_category"] = main, sub  # joined labels, as the API's readers give them
            return doc
        if self.name == "insights":
            return D.insight_doc(row)
        if self.name == "budgets":
            with self.conn.cursor(row_factory=dict_row) as cur:
                # the lines as sql.budgets reads them (the backend's own statement, compiled)
                stmt = B._select_allocations().where(B.a.c.budget_id == bindparam("budget_id"))
                compiled = stmt.compile(dialect=postgresql.dialect())
                cur.execute(str(compiled), {**compiled.params, "budget_id": row["id"]})
                return D.budget_doc(row, cur.fetchall())
        if self.name == "notification_preferences":
            return {"_id": row["user_id"], **row}
        return D.row_to_doc(row)

    def _to_row(self, doc: Dict[str, Any], memo: Optional[dict] = None) -> Dict[str, Any]:
        if self.name in BOOK_DATA and "user_id" in doc:
            person = doc["user_id"]
            doc = {k: v for k, v in doc.items() if k != "user_id"}
            doc.setdefault("book_id", self._book_of(person))
        if self.name == "transactions":
            row = D.transaction_row(doc)
            names = [row.pop(k, None) for k in ("main_category", "sub_category")]
            for k in ("main_category_id", "main_category_my", "sub_category_my"):
                row.pop(k, None)
            memo = {} if memo is None else memo  # a batch shares one memo: one lookup per distinct category / account
            if not row.get("category_id"):  # a suite naming the category: the id of the category with those names
                leg = bool(row.get("move_id") or row.get("transfer_id"))
                key = (row["type"], *names, leg)
                if key not in memo:
                    memo[key] = category_id_for(self.conn, row["type"], *names, transfer=leg)
                row["category_id"] = memo[key]
            if "has_accounts" not in memo:
                memo["has_accounts"] = has_accounts(self.conn)
            if memo["has_accounts"] and not row.get("account_id"):  # the book's default account, as the server picks
                key = ("account", row.get("book_id"), row.get("currency") or "usd")
                if key not in memo:
                    memo[key] = account_id_for(self.conn, *key[1:])
                row["account_id"] = memo[key]
        elif self.name == "insights":
            row = D.insight_row(doc)
        elif self.name == "budgets":
            row = D.budget_row(doc)
        else:
            row = {(self.pk if k == "_id" else k): v for k, v in doc.items()}
        unknown = [k for k in row if k not in self.cols]
        for k in unknown:
            row.pop(k)
        if unknown:
            print(f"[pgcompat] {self.name}: ignored fields {unknown}", file=sys.stderr)
        return {k: self._value(k, v) for k, v in row.items()}

    # ----------------------------------------------------------- reads
    def find(self, flt=None, projection=None, sort=None, limit=0) -> Cursor:
        where, params = self._where(flt)
        q = sql.SQL("SELECT * FROM ") + self._source() + sql.SQL(" WHERE ") + where
        with self.conn.cursor(row_factory=dict_row) as cur:
            cur.execute(q, params)
            rows = cur.fetchall()
        names = self._category_names() if self.name == "transactions" and rows else None
        result = Cursor(self._to_doc(r, names) for r in rows)
        if sort:
            result.sort(sort)
        return result.limit(limit)

    def find_one(self, flt=None, projection=None, sort=None):
        rows = self.find(flt, sort=sort)
        return rows[0] if rows else None

    def count_documents(self, flt=None, limit=0):
        where, params = self._where(flt)
        q = sql.SQL("SELECT count(*) FROM ") + self._source() + sql.SQL(" WHERE ") + where
        with self.conn.cursor() as cur:
            cur.execute(q, params)
            n = cur.fetchone()[0]
        return min(n, limit) if limit else n

    def distinct(self, field, flt=None):
        return sorted({d.get(field) for d in self.find(flt)})

    # ----------------------------------------------------------- writes
    def _insert_sql(self, row):
        return sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
            sql.Identifier(self.name), sql.SQL(", ").join(map(sql.Identifier, row)), sql.SQL(", ").join(sql.Placeholder() * len(row)))

    def _insert_allocations(self, cur, allocations):
        for a in allocations:
            a = {k: (Decimal(str(v)) if isinstance(v, float) else v) for k, v in a.items()}
            cur.execute("INSERT INTO budget_allocations (budget_id, position, category_id,"
                        " allocated_amount) VALUES (%(budget_id)s, %(position)s, %(category_id)s, %(allocated_amount)s)", a)

    def _lines_with_ids(self, cur, category_budgets):
        """Test docs name their budget lines ("main_category" and maybe "sub_category"); a line is stored by category id,
        so a line without one gets the id of the seeded outflow category with those names (a main's for a main-only line)."""
        lines = []
        for cat in category_budgets or []:
            cat = cat.model_dump() if hasattr(cat, "model_dump") else dict(cat)
            if not cat.get("category_id"):
                cur.execute("SELECT id FROM categories WHERE type = 'outflow' AND parent_id IS NULL"
                            " AND lower(name) = lower(%s) ORDER BY hidden, position LIMIT 1", (cat["main_category"],))
                main = cur.fetchone()
                if main is None:
                    raise ValueError(f"pgcompat: no outflow category {cat['main_category']!r} for a budget line")
                sub = (cat.get("sub_category") or "").strip()
                found = main
                if sub:
                    cur.execute("SELECT id FROM categories WHERE parent_id = %s AND lower(name) = lower(%s)"
                                " ORDER BY hidden, position LIMIT 1", (main[0], sub))
                    found = cur.fetchone()
                    if found is None:
                        raise ValueError(f"pgcompat: no sub-category {sub!r} under {cat['main_category']!r}")
                cat = {**cat, "category_id": found[0]}
            lines.append(cat)
        return lines

    def _insert_budget(self, doc):
        """Budget row + one allocation row per entry of category_budgets."""
        row = self._to_row(doc)
        with self.conn.transaction(), self.conn.cursor() as cur:
            cur.execute(self._insert_sql(row), list(row.values()))
            lines = self._lines_with_ids(cur, doc.get("category_budgets") or [])
            self._insert_allocations(cur, D.allocation_rows(row["id"], lines))
        return Result(inserted_id=doc.get("_id"))

    def insert_one(self, doc):
        if self.name == "budgets":
            return self._insert_budget(doc)
        _refuse_plan_fields(self.name, doc)
        row = self._to_row(doc)
        with self.conn.cursor() as cur:
            cur.execute(self._insert_sql(row), list(row.values()))
        return Result(inserted_id=doc.get("_id"))

    def insert_many(self, docs, ordered=True):
        if self.name == "budgets":
            return Result(inserted_ids=[self.insert_one(d).inserted_id for d in docs])
        for d in docs:
            _refuse_plan_fields(self.name, d)
        memo = {}
        rows = [self._to_row(d, memo) for d in docs]
        by_shape = {}
        for row in rows:
            by_shape.setdefault(tuple(row), []).append(list(row.values()))
        with self.conn.transaction(), self.conn.cursor() as cur:
            for shape, values in by_shape.items():
                cur.executemany(self._insert_sql(dict.fromkeys(shape)), values)
        return Result(inserted_ids=[d.get("_id") for d in docs])

    def _update(self, flt, update, many: bool) -> Result:
        assignments, params = [], []
        categories = None
        for op in ("$set", "$unset", "$inc"):
            _refuse_plan_fields(self.name, update.get(op) or {})
        for field, value in (update.get("$set") or {}).items():
            if self.name == "budgets" and field == "category_budgets":
                categories = value
                continue
            if self.name == "budgets" and field in D._BUDGET_DERIVED:
                continue  # worked out when a budget is read, not stored
            col = self._col(field)
            assignments.append(sql.Identifier(col) + sql.SQL(" = %s")); params.append(self._value(col, value))
        for field in (update.get("$unset") or {}):
            col = self._col(field)
            c = self.cols[col]
            if c.nullable:
                assignments.append(sql.Identifier(col) + sql.SQL(" = NULL"))
            else:
                assignments.append(sql.Identifier(col) + sql.SQL(" = DEFAULT"))
        for field, inc in (update.get("$inc") or {}).items():
            col = self._col(field)
            assignments.append(sql.Identifier(col) + sql.SQL(" = COALESCE({}, 0) + %s").format(sql.Identifier(col)))
            params.append(inc)
        if not assignments and (categories is not None or (self.name == "budgets" and update.get("$set"))):
            assignments.append(sql.SQL("updated_at = updated_at"))  # only the allocations (or derived fields) change
        if not assignments:
            raise NotImplementedError(f"pgcompat: update {update}")
        target, wparams = self._targets(flt, many)
        q = (sql.SQL("UPDATE {} SET ").format(sql.Identifier(self.name)) + sql.SQL(", ").join(assignments)
             + sql.SQL(" WHERE ") + target + sql.SQL(" RETURNING id" if categories is not None else ""))
        with self.conn.cursor() as cur:
            cur.execute(q, params + wparams)
            n = cur.rowcount
            if categories is not None:
                for (budget_id,) in cur.fetchall():
                    cur.execute("DELETE FROM budget_allocations WHERE budget_id = %s", (budget_id,))
                    self._insert_allocations(cur, D.allocation_rows(budget_id, self._lines_with_ids(cur, categories)))
        return Result(matched=n, modified=n)

    def update_one(self, flt, update, upsert=False):
        return self._update(flt, update, many=False)

    def update_many(self, flt, update, upsert=False):
        return self._update(flt, update, many=True)

    def _delete(self, flt, many: bool) -> Result:
        target, params = self._targets(flt, many)
        q = sql.SQL("DELETE FROM {} WHERE ").format(sql.Identifier(self.name)) + target
        with self.conn.cursor() as cur:
            cur.execute(q, params)
            return Result(deleted=cur.rowcount)

    def delete_one(self, flt):
        return self._delete(flt, many=False)

    def delete_many(self, flt=None):
        return self._delete(flt or {}, many=True)

    def aggregate(self, *_a, **_k):
        raise NotImplementedError(f"pgcompat: aggregate on {self.name} - rewrite this test step in SQL")


class CompatDB:
    """Attribute access like a pymongo Database: db.users, db["goals"], ..."""

    def __init__(self):
        self._pg = psycopg.connect(PG_DSN, autocommit=True)

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        if name not in TABLES:
            raise AttributeError(f"no table {name!r}")
        return PgCollection(self._pg, name)

    def __getitem__(self, name):
        return getattr(self, name)

    def list_collection_names(self):
        return sorted(TABLES)

    def category_id(self, type_: str, main: str, sub: str, transfer: bool = False) -> str:
        """The id of the sub category (main, sub) of `type_` (see category_id_for), for raw INSERTs of entries."""
        return category_id_for(self._pg, type_, main, sub, transfer)

    def account_id(self, book_id: str, currency: str = "usd") -> Optional[str]:
        """The default account of a book in a currency (see account_id_for), for raw INSERTs of entries."""
        return account_id_for(self._pg, book_id, currency)

    def sql(self, query: str, *params):
        """Escape hatch for suites: run raw SQL, return rows as dicts."""
        with self._pg.cursor(row_factory=dict_row) as cur:
            cur.execute(query, params)
            return cur.fetchall() if cur.description else cur.rowcount


class AsyncCollection:
    """Awaitable facade (motor-like) over a collection, for suites that used backend motor collections."""

    def __init__(self, coll):
        self._c = coll

    def __getattr__(self, op):
        target = getattr(self._c, op)

        async def call(*a, **k):
            return target(*a, **k)
        return call


def async_collection(name: str) -> AsyncCollection:
    return AsyncCollection(getattr(get_db(), name))


def get_db() -> CompatDB:
    return CompatDB()


def reset_postgres() -> None:
    """Empty every application table (keeps the schema and alembic_version).

    plan_limits, plan_settings and admin_tags are kept: the migration seeds them and nothing else does.
    """
    keep = ("plan_limits", "plan_settings", "admin_tags")
    with psycopg.connect(PG_DSN, autocommit=True) as conn:
        names = ", ".join(t.name for t in T.metadata.sorted_tables if t.name not in keep)
        conn.execute(f"TRUNCATE {names} CASCADE")
