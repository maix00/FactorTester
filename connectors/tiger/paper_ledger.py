"""Device-owned paper order receipts and broker observations."""
from contextlib import closing, contextmanager
from decimal import Decimal, InvalidOperation
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import time
from uuid import UUID


class PaperOrderError(ValueError):
    pass


def _request_id(value):
    if not isinstance(value, str):
        raise PaperOrderError("paper_invalid_request")
    try:
        if str(UUID(value)) == value:
            return value
    except ValueError:
        pass
    raise PaperOrderError("paper_invalid_request")


def _intent(message):
    request_id = _request_id(message.get("request_id"))
    instrument = message.get("instrument")
    side = message.get("side")
    quantity = message.get("quantity")
    price = message.get("limit_price")
    if (not isinstance(instrument, str) or not re.fullmatch("[A-Z][A-Z0-9.]{0,11}", instrument)
            or side not in ("BUY", "SELL") or type(quantity) is not int or not 1 <= quantity <= 100
            or not isinstance(price, str) or not re.fullmatch(r"[0-9]{1,5}(\.[0-9]{1,4})?", price)):
        raise PaperOrderError("paper_invalid_request")
    price = Decimal(price)
    if not Decimal("0.01") <= price <= 10000 or price * quantity > 10000:
        raise PaperOrderError("paper_invalid_request")
    return request_id, {
        "instrument": instrument, "side": side, "quantity": quantity,
        "limit_price": format(price.normalize(), "f"),
    }


class PaperLedger:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Open an existing user-owned regular file or create it with private permissions.
        if not path.exists():
            try:
                path.touch(mode=0o600, exist_ok=False)
            except FileExistsError:
                pass
        if (path.is_symlink() or not path.is_file() or path.stat().st_uid != os.getuid()
                or path.stat().st_mode & 0o077 or path.stat().st_size > 16 * 1024 * 1024):
            raise PaperOrderError("paper_ledger_not_private")
        with self._transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS paper_orders (
                account_key TEXT NOT NULL,
                request_id TEXT NOT NULL,
                intent TEXT NOT NULL,
                broker_order_number INTEGER NOT NULL,
                projection TEXT NOT NULL,
                PRIMARY KEY (account_key, request_id)
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS paper_order_events (
                seq INTEGER PRIMARY KEY,
                account_key TEXT NOT NULL,
                request_id TEXT NOT NULL,
                observed_at_ns INTEGER NOT NULL,
                projection TEXT NOT NULL
            )""")

    @contextmanager
    def _transaction(self):
        with closing(sqlite3.connect(self.path, timeout=2)) as db, db:
            db.execute("PRAGMA synchronous = FULL")
            page_size = db.execute("PRAGMA page_size").fetchone()[0]
            db.execute(f"PRAGMA max_page_count = {16 * 1024 * 1024 // page_size}")
            db.execute("BEGIN IMMEDIATE")
            yield db

    @staticmethod
    def account_key(account):
        return hashlib.sha256(("paper\0" + account).encode()).hexdigest()

    @staticmethod
    def _entry(db, account, request_id):
        row = db.execute(
            "SELECT intent, broker_order_number, projection FROM paper_orders WHERE account_key=? AND request_id=?",
            (account, request_id),
        ).fetchone()
        return (json.loads(row[0]), row[1], json.loads(row[2])) if row else None

    @staticmethod
    def _record(db, account, request_id, projection):
        encoded = json.dumps(projection, sort_keys=True, separators=(",", ":"))
        changed = db.execute(
            "UPDATE paper_orders SET projection=? WHERE account_key=? AND request_id=? AND projection<>?",
            (encoded, account, request_id, encoded),
        ).rowcount
        if changed:
            db.execute(
                "INSERT INTO paper_order_events (account_key,request_id,observed_at_ns,projection) VALUES(?,?,?,?)",
                (account, request_id, time.time_ns(), encoded),
            )

    def submit(self, account, message, broker):
        request_id, intent = _intent(message)
        with self._transaction() as db:
            entry = self._entry(db, account, request_id)
            if entry:
                if entry[0] != intent:
                    raise PaperOrderError("paper_request_conflict")
                return entry[2]
        # Reserving a broker number creates no order. If two callers race, only the winner submits.
        order = broker.prepare(intent)
        number = order.order_id
        if type(number) is not int or number <= 0:
            raise PaperOrderError("paper_invalid_broker_number")
        pending = {"request_id": request_id, "status": "uncertain", "filled_quantity": "0"}
        with self._transaction() as db:
            entry = self._entry(db, account, request_id)
            if entry:
                if entry[0] != intent:
                    raise PaperOrderError("paper_request_conflict")
                return entry[2]
            db.execute("INSERT INTO paper_orders VALUES(?,?,?,?,?)",
                       (account, request_id, json.dumps(intent), number, ""))
            self._record(db, account, request_id, pending)
        # The intent and lookup key are durable before calling the broker. No retry can submit it again.
        try:
            broker_id = broker.submit(order)
        except Exception:
            return pending
        if not broker_id:
            return pending
        accepted = {**pending, "status": "submitted"}
        with self._transaction() as db:
            current = self._entry(db, account, request_id)[2]
            if current["status"] == "uncertain":
                self._record(db, account, request_id, accepted)
                return accepted
            return current

    def refresh(self, account, message, broker):
        request_id = _request_id(message.get("request_id"))
        with self._transaction() as db:
            entry = self._entry(db, account, request_id)
        if not entry:
            raise PaperOrderError("paper_order_unknown")
        intent, number, _ = entry
        found = broker.lookup(number)
        if found is None:
            return entry[2]
        if (found.order_id != number or found.contract.symbol != intent["instrument"]
                or found.action != intent["side"] or found.quantity != intent["quantity"]):
            raise PaperOrderError("paper_broker_order_mismatch")
        try:
            filled = Decimal(str(found.filled))
        except InvalidOperation as exc:
            raise PaperOrderError("paper_broker_order_mismatch") from exc
        if not filled.is_finite() or not 0 <= filled <= intent["quantity"]:
            raise PaperOrderError("paper_broker_order_mismatch")
        status = getattr(found.status, "name", found.status)
        statuses = {
            "NEW": "submitted", "PENDING_NEW": "submitted", "HELD": "submitted",
            "PARTIALLY_FILLED": "partially_filled", "FILLED": "filled", "CANCELLED": "cancelled",
            "REJECTED": "rejected", "EXPIRED": "expired", "PENDING_CANCEL": "submitted",
        }
        if status not in statuses:
            raise PaperOrderError("paper_broker_order_unknown_status")
        state = statuses[status]
        if state == "filled" and filled != intent["quantity"]:
            raise PaperOrderError("paper_broker_order_mismatch")
        if state == "submitted" and filled > 0:
            state = "partially_filled"
        projection = {"request_id": request_id, "status": state, "filled_quantity": format(filled.normalize(), "f")}
        with self._transaction() as db:
            current = self._entry(db, account, request_id)[2]
            if (current["status"] in {"filled", "cancelled", "rejected", "expired"}
                    or Decimal(current["filled_quantity"]) > filled):
                return current
            self._record(db, account, request_id, projection)
        return projection

    def cancel(self, account, message, broker):
        current = self.refresh(account, message, broker)
        if current["status"] in {"filled", "cancelled", "rejected", "expired"}:
            return current
        with self._transaction() as db:
            _, number, _ = self._entry(db, account, current["request_id"])
        broker.cancel(number)
        return self.refresh(account, message, broker)
