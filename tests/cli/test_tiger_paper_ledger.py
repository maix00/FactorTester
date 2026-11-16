from pathlib import Path
import sqlite3
import sys
from types import SimpleNamespace
from uuid import uuid4

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "connectors/tiger"))
from paper_ledger import PaperLedger, PaperOrderError
from serve import TigerPaperBroker


class Broker:
    def __init__(self):
        self.submissions = 0
        self.timed_out = False
        self.result = None

    def prepare(self, intent):
        return SimpleNamespace(order_id=71, **intent)

    def submit(self, order):
        self.submissions += 1
        if self.timed_out:
            raise TimeoutError
        return 172

    def lookup(self, number):
        assert number == 71
        return self.result

    def cancel(self, number):
        assert number == 71
        self.result.status = "CANCELLED"


def order_request():
    return {
        "request_id": str(uuid4()), "instrument": "AAPL", "side": "BUY",
        "quantity": 1, "limit_price": "100.20",
    }


def test_timeout_and_restart_never_resubmit_and_can_reconcile(tmp_path):
    path = tmp_path / "paper.sqlite"
    account = PaperLedger.account_key("fixture-paper")
    broker = Broker()
    broker.timed_out = True
    request = order_request()
    first = PaperLedger(path).submit(account, request, broker)
    assert first["status"] == "uncertain"

    reopened = PaperLedger(path)
    assert reopened.submit(account, {**request, "limit_price": "100.2000"}, broker) == first
    assert broker.submissions == 1
    with pytest.raises(PaperOrderError, match="paper_request_conflict"):
        reopened.submit(account, {**request, "quantity": 2}, broker)

    broker.result = SimpleNamespace(
        order_id=71, contract=SimpleNamespace(symbol="AAPL"), action="BUY",
        quantity=1, filled=1, status=SimpleNamespace(name="FILLED", value="Filled"),
    )
    filled = reopened.refresh(account, request, broker)
    assert filled == {"status": "filled", "request_id": request["request_id"], "filled_quantity": "1"}
    assert PaperLedger(path).refresh(account, request, broker) == filled
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM paper_order_events").fetchone()[0] == 2


def test_broker_projection_is_bound_to_order_and_account(tmp_path):
    ledger = PaperLedger(tmp_path / "paper.sqlite")
    account = ledger.account_key("fixture-paper")
    broker = Broker()
    request = order_request()
    assert ledger.submit(account, request, broker)["status"] == "submitted"
    with pytest.raises(PaperOrderError, match="paper_order_unknown"):
        ledger.refresh(ledger.account_key("another-paper"), request, broker)
    broker.result = SimpleNamespace(
        order_id=71, contract=SimpleNamespace(symbol="MSFT"), action="BUY",
        quantity=1, filled=0, status="HELD",
    )
    with pytest.raises(PaperOrderError, match="paper_broker_order_mismatch"):
        ledger.refresh(account, request, broker)


def test_live_broker_rejected_before_sdk_access():
    with pytest.raises(PaperOrderError, match="paper_account_required"):
        TigerPaperBroker(SimpleNamespace(is_paper=False))


def test_cancellation_records_the_broker_observation(tmp_path):
    path = tmp_path / "paper.sqlite"
    ledger = PaperLedger(path)
    account = ledger.account_key("fixture-paper")
    broker = Broker()
    request = order_request()
    ledger.submit(account, request, broker)
    broker.result = SimpleNamespace(
        order_id=71, contract=SimpleNamespace(symbol="AAPL"), action="BUY",
        quantity=1, filled=0, status="HELD",
    )
    assert ledger.cancel(account, request, broker)["status"] == "cancelled"
    assert PaperLedger(path).refresh(account, request, broker)["status"] == "cancelled"
