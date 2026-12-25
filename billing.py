import re
from datetime import date, datetime


def days_left(due: str | None, today: date) -> int | None:
    if not isinstance(due, str):
        return None
    due = re.sub(r"(?<=\d)(st|nd|rd|th)\b", "", due.strip(), flags=re.IGNORECASE)
    for fmt in ("%d %B %Y", "%d %b %Y"):
        try:
            return (datetime.strptime(due, fmt).date() - today).days
        except ValueError:
            pass
    return None
