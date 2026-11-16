"""Standalone Tiger connector for TradeResearch's device protocol."""
import argparse
from decimal import Decimal
import hmac
import json
import logging
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from adapter import _client, _rows, _safe_error_code, perform
from paper_ledger import PaperLedger, PaperOrderError


class TigerPaperBroker:
    def __init__(self, config):
        if not config.is_paper:
            raise PaperOrderError("paper_account_required")
        from tigeropen.trade.trade_client import TradeClient

        self.account = config.account
        self.client = TradeClient(config)

    def prepare(self, intent):
        from tigeropen.common.util.contract_utils import stock_contract

        return self.client.create_order(
            account=self.account, contract=stock_contract(intent["instrument"], "USD"),
            action=intent["side"], order_type="LMT", quantity=intent["quantity"],
            limit_price=float(Decimal(intent["limit_price"])), time_in_force="DAY",
            outside_rth=False,
        )

    def submit(self, order):
        if order.account != self.account:
            raise PaperOrderError("paper_account_required")
        return self.client.place_order(order)

    def lookup(self, number):
        order = self.client.get_order(account=self.account, order_id=number)
        if order is not None and order.account != self.account:
            raise PaperOrderError("paper_account_required")
        return order

    def cancel(self, number):
        order = self.lookup(number)
        if order is None or not order.id:
            raise PaperOrderError("paper_order_unknown")
        self.client.cancel_order(account=self.account, id=order.id)


def read_account(config, client, operation, parameters):
    if operation == "quote":
        symbol = parameters.get("instrument")
        if not isinstance(symbol, str) or not symbol.isascii() or not symbol.isalnum() or len(symbol) > 16:
            raise ValueError("invalid_instrument")
        rows = _rows(client.get_stock_briefs([symbol]))
        if any(str(row.get("symbol") or "") != symbol for row in rows):
            raise ValueError("quote_identity_mismatch")
        return {"received": bool(rows)}
    from tigeropen.trade.trade_client import TradeClient

    trade = TradeClient(config)
    orders = trade.get_orders(account=config.account, limit=50)
    positions = trade.get_positions(account=config.account)
    if orders is None or positions is None:
        raise ValueError("account_unavailable")
    if any(item.account != config.account for item in [*orders, *positions]):
        raise ValueError("account_mismatch")
    result = {"orders_sample": len(orders), "positions": len(positions),
              "stock_positions": len(positions)}  # Readable by existing clients.
    if operation == "account_reconcile":
        checked = missing = changed = 0
        for order in orders[:3]:
            if not order.id:
                missing += 1
                continue
            detail = trade.get_order(account=config.account, id=order.id)
            if detail is None:
                missing += 1
                continue
            if detail.account != config.account or detail.id != order.id:
                raise ValueError("account_mismatch")
            checked += 1
            changed += (order.status, order.filled) != (detail.status, detail.filled)
        result.update(orders_checked=checked, missing_details=missing, changed_since_listing=changed)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18731)
    parser.add_argument("--paper-config", type=Path, required=True)
    parser.add_argument("--live-config", type=Path, required=True)
    parser.add_argument("--token-file", type=Path, required=True)
    parser.add_argument("--paper-ledger", type=Path, help="private SQLite file; enables paper order operations")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("port must be in 1024..65535")
    # Generate explicitly because the token grants access to the local service.
    if not args.token_file.is_file() or args.token_file.stat().st_mode & 0o077:
        parser.error("use a private token file (0600)")
    with args.token_file.open() as stream:
        token = stream.read(257).strip()
    if not 32 <= len(token) <= 256 or not token.isascii():
        parser.error("token must be 32–256 ASCII characters")
    configs = {"paper": args.paper_config, "live": args.live_config}
    ledger = PaperLedger(args.paper_ledger) if args.paper_ledger else None
    logging.disable(logging.CRITICAL)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_POST(self):
            try:
                if self.path != "/traderesearch/v1":
                    self.send_error(404)
                    return
                self.connection.settimeout(5)
                length = int(self.headers.get("Content-Length", 0))
                if not 1 <= length <= 65536:
                    self.send_error(400)
                    return
                message = json.loads(self.rfile.read(length))
                provided = message.get("credential", {}).get("token", "")
                if not isinstance(provided, str) or not hmac.compare_digest(provided.encode(), token.encode()):
                    self.send_error(403)
                    return
                mode = message.get("mode")
                operation = message.get("operation")
                paper_operations = {"paper_submit", "paper_order", "paper_cancel"}
                paper_operation = operation in paper_operations
                if mode not in configs or (
                    paper_operation and (mode != "paper" or ledger is None)
                ) or operation not in ({"probe", "quote", "account_snapshot", "account_reconcile"} | paper_operations):
                    self.send_error(400)
                    return
                import hashlib
                path = configs[mode].resolve(strict=True)
                stat = path.stat()
                if stat.st_mode & 0o077 or stat.st_size > 65536:
                    self.send_error(400)
                    return
                req = {"operation": "probe", "mode": mode, "credential": {
                    "properties_path": str(path), "properties_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                }}
                if operation == "probe":
                    result = perform(req)
                    response = {"mode": mode, "connection": result["connection"]}
                else:
                    config, client = _client(req)
                    if paper_operation:
                        broker = TigerPaperBroker(config)
                        account = ledger.account_key(broker.account)
                        action = {"paper_submit": ledger.submit, "paper_order": ledger.refresh,
                                  "paper_cancel": ledger.cancel}[operation]
                        response = {"mode": mode, **action(account, message, broker)}
                    else:
                        response = {"mode": mode, **read_account(config, client, operation, message)}
            except PaperOrderError as error:
                response = {"mode": locals().get("mode"), "status": "error", "code": str(error)}
            except Exception as error:
                response = {"mode": locals().get("mode"), "connection": "failed", "code": _safe_error_code(error)}
            encoded = json.dumps(response, allow_nan=False).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

    with HTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
