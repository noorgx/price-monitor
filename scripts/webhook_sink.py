"""Local webhook receiver: verifies X-Monitor-Signature (HMAC-SHA256 over "<t>.<body>"), keeps every
delivery in memory, answers 500 to the first delivery of an event when FAIL_FIRST=1 (to test retries).
GET /deliveries lists what arrived."""

import hashlib
import hmac
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SECRET = os.environ.get("WEBHOOK_SECRET", "local-webhook-secret-123")
FAIL_FIRST = os.environ.get("FAIL_FIRST") == "1"
deliveries: list[dict] = []
seen: set[str] = set()


def valid(header: str, body: bytes) -> bool:
    parts = dict(p.split("=", 1) for p in header.split(",") if "=" in p)
    t, sig = parts.get("t", "0"), parts.get("v1", "")
    want = hmac.new(SECRET.encode(), f"{t}.".encode() + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, sig) and abs(time.time() - int(t)) < 300


class H(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("content-length", 0)))
        ok = valid(self.headers.get("x-monitor-signature", ""), body)
        event_id = self.headers.get("x-monitor-event", "")
        first = event_id not in seen
        seen.add(event_id)
        deliveries.append(
            {"event_id": event_id, "signature_valid": ok, "first_delivery": first, "body": json.loads(body or b"{}")}
        )
        status = 500 if (FAIL_FIRST and first) else (200 if ok else 401)
        self.send_response(status)
        self.end_headers()

    def do_GET(self):
        # /stats: counts only; /deliveries: everything (can be large).
        if self.path.startswith("/stats"):
            out = {
                "deliveries": len(deliveries),
                "events": len(seen),
                "signatures_valid": sum(d["signature_valid"] for d in deliveries),
                "by_type": {},
            }
            for d in deliveries:
                t = d["body"].get("type", "?")
                out["by_type"][t] = out["by_type"].get(t, 0) + 1
        else:
            out = deliveries
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(out).encode())

    def log_message(self, *a):
        pass


ThreadingHTTPServer(("0.0.0.0", 8099), H).serve_forever()
