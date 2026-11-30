"""Optional Google Calendar sync via a service account.
A host shares their calendar with the service account's email, then pastes the calendar id on the charger.
Every function degrades gracefully: the booking database stays the source of truth."""
import json, os, datetime as dt
from . import config

SCOPES = ["https://www.googleapis.com/auth/calendar"]
_session = None


def configured():
    return bool(config.GOOGLE_SA)


def _client():
    global _session
    if _session is not None:
        return _session
    from google.oauth2 import service_account
    from google.auth.transport.requests import AuthorizedSession
    raw = config.GOOGLE_SA
    info = json.loads(raw) if raw.lstrip().startswith("{") else json.load(open(os.path.expanduser(raw)))
    creds = service_account.Credentials.from_service_account_info(info, scopes=SCOPES)
    _session = AuthorizedSession(creds)
    return _session


def busy_hours(calendar_id, date):
    """Hours (IST) of `date` where the host's own calendar shows a conflict. Empty set if not configured."""
    if not (configured() and calendar_id):
        return set()
    try:
        body = {"timeMin": f"{date}T00:00:00+05:30", "timeMax": f"{date}T23:59:59+05:30", "timeZone": "Asia/Kolkata",
                "items": [{"id": calendar_id}]}
        r = _client().post("https://www.googleapis.com/calendar/v3/freeBusy", json=body, timeout=8)
        r.raise_for_status()
        out = set()
        for b in r.json()["calendars"][calendar_id].get("busy", []):
            s = dt.datetime.fromisoformat(b["start"].replace("Z", "+00:00")).astimezone(dt.timezone(dt.timedelta(hours=5, minutes=30)))
            e = dt.datetime.fromisoformat(b["end"].replace("Z", "+00:00")).astimezone(dt.timezone(dt.timedelta(hours=5, minutes=30)))
            h = s.hour
            while h < 24 and dt.datetime.combine(s.date(), dt.time(h), tzinfo=s.tzinfo) < e and s.date().isoformat() == date:
                out.add(h)
                h += 1
        return out
    except Exception:
        return set()


def create_event(calendar_id, summary, date, start_hour, hours, description=""):
    """Returns (status, event_id). status: created | failed | not_configured."""
    if not (configured() and calendar_id):
        return "not_configured", None
    try:
        end = start_hour + hours
        body = {"summary": summary, "description": description,
                "start": {"dateTime": f"{date}T{start_hour:02d}:00:00+05:30", "timeZone": "Asia/Kolkata"},
                "end": {"dateTime": f"{date}T{end:02d}:00:00+05:30" if end < 24 else f"{date}T23:59:00+05:30", "timeZone": "Asia/Kolkata"}}
        r = _client().post(f"https://www.googleapis.com/calendar/v3/calendars/{calendar_id}/events", json=body, timeout=8)
        r.raise_for_status()
        return "created", r.json().get("id")
    except Exception:
        return "failed", None


def delete_event(calendar_id, event_id):
    if not (configured() and calendar_id and event_id):
        return
    try:
        _client().delete(f"https://www.googleapis.com/calendar/v3/calendars/{calendar_id}/events/{event_id}", timeout=8)
    except Exception:
        pass
