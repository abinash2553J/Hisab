from datetime import date
from billing import days_left


def test_days_left():
    today = date(2026, 12, 25)
    assert days_left("10 January 2027", today) == 16
    assert days_left("20 Dec 2026", today) == -5
    assert days_left("03/04/2027", today) is None
    assert days_left(None, today) is None
