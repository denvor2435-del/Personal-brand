"""Time zone helpers. All storage is UTC; display is UK / US Eastern / US Central.
DST is handled by the IANA database via zoneinfo, never by fixed offsets."""
from datetime import datetime, date, time, timedelta, timezone
from zoneinfo import ZoneInfo

UK = ZoneInfo("Europe/London")
ET = ZoneInfo("America/New_York")
CT = ZoneInfo("America/Chicago")
UTC = timezone.utc
DISPLAY = [("UK", UK), ("ET", ET), ("CT", CT)]
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def zone(name):
    return ZoneInfo(name)


def now_utc():
    return datetime.now(UTC)


def local(d: date, hhmm: str, tzname: str) -> datetime:
    """Wall-clock time on a date in a zone -> aware datetime. Nonexistent times (spring-forward
    gap) are shifted forward by fold handling of zoneinfo; we normalise via UTC round-trip."""
    h, m = map(int, hhmm.split(":"))
    dt = datetime.combine(d, time(h, m), tzinfo=ZoneInfo(tzname))
    return dt.astimezone(UTC).astimezone(ZoneInfo(tzname))


def parse_iso(s: str) -> datetime:
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError(f"Timestamp without time zone: {s}")
    return dt


def fmt3(dt: datetime) -> str:
    """'Tue 08 Dec 14:00 UK | 09:00 ET | 08:00 CT'"""
    dt = dt.astimezone(UK)
    parts = [dt.strftime("%a %d %b %H:%M UK")]
    for label, z in DISPLAY[1:]:
        o = dt.astimezone(z)
        day = "" if o.date() == dt.date() else o.strftime(" (%a)")
        parts.append(o.strftime(f"%H:%M {label}") + day)
    return " | ".join(parts)


def offsets(d: date):
    noon = datetime.combine(d, time(12), tzinfo=UTC)
    return {label: noon.astimezone(z).utcoffset() for label, z in DISPLAY}


def uk_us_gap_hours(d: date) -> float:
    o = offsets(d)
    return (o["UK"] - o["ET"]).total_seconds() / 3600


def dst_mismatch(d: date) -> bool:
    """True in the weeks when UK and US clocks have changed on different dates
    (UK-ET gap is 4h instead of the usual 5h)."""
    return uk_us_gap_hours(d) != 5
