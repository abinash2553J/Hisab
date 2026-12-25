from datetime import date, datetime


def days_left(due: str | None, today: date) -> int | None:
    if not isinstance(due, str):
        return None
    text = due.strip()
    for fmt in ("%d %B %Y", "%d %b %Y"):
        try:
            return (datetime.strptime(text, fmt).date() - today).days
        except ValueError:
            pass
    return None
