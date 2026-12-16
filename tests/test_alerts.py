import hashlib
import hmac

from monitor.alerts import run_event, sign


def test_run_event_keeps_a_string_id():
    e = run_event({"id": 7, "crawler": "rust-fetcher", "failures": ["error rate 9%"]})
    assert e["id"] == "run-7" and e["run_id"] == 7 and e["type"] == "crawl.unhealthy"


def test_signature_covers_time_and_body():
    header = sign(b'{"a":1}', t=1700000000, secret="s")
    t, v1 = (p.split("=", 1)[1] for p in header.split(","))
    assert t == "1700000000"
    assert v1 == hmac.new(b"s", b'1700000000.{"a":1}', hashlib.sha256).hexdigest()
