"""Standalone Tiger connector for TradeResearch's device protocol."""
import argparse
import hmac
import json
import logging
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from adapter import _client, _rows, _safe_error_code, perform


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
    return {"orders_sample": len(orders), "stock_positions": len(positions)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18731)
    parser.add_argument("--paper-config", type=Path, required=True)
    parser.add_argument("--live-config", type=Path, required=True)
    parser.add_argument("--token-file", type=Path, required=True)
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
                if mode not in configs or operation not in {"probe", "quote", "account_snapshot"}:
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
                    response = {"mode": mode, **read_account(config, client, operation, message)}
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
