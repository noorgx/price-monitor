from monitor.parse import cents, in_stock


def test_cents_matches_the_rust_rule():
    assert cents("$1,234.50") == 123_450
    assert cents("£51.77") == 5177
    assert cents("12.5") == 1250
    assert cents("7") == 700
    assert cents("call us") is None
    assert cents(None) is None


def test_stock_text():
    assert in_stock(" In stock (22 available) ") is True
    assert in_stock("Out of stock") is False
    assert in_stock(None) is None
