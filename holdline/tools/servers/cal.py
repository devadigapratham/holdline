"""Calendar server."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from mcp.server.mcpserver.exceptions import ToolError

from holdline.tools.spec import ParamSpec, ToolSpec, dumps
from holdline.tools.world import Event, World

SERVER = "calendar"
WORK_START = time(9, 0)
WORK_END = time(17, 0)


def _parse_date(text: str) -> date:
    try:
        return date.fromisoformat(text.strip()[:10])
    except ValueError as exc:
        raise ToolError(f"Invalid date '{text}'; use YYYY-MM-DD.") from exc


def _parse_dt(text: str) -> datetime:
    try:
        return datetime.fromisoformat(text.strip().replace("Z", "")).replace(tzinfo=None, second=0, microsecond=0)
    except ValueError as exc:
        raise ToolError(f"Invalid datetime '{text}'; use YYYY-MM-DDTHH:MM.") from exc


def _event_dict(e: Event) -> dict:
    return {
        "id": e.id,
        "title": e.title,
        "start": e.start.isoformat(timespec="minutes"),
        "end": e.end.isoformat(timespec="minutes"),
        "attendees": e.attendees,
        "location": e.location,
        "description": e.description,
    }


def list_events(world: World, start_date: str, end_date: str = "") -> str:
    start = datetime.combine(_parse_date(start_date), time.min)
    end = datetime.combine(_parse_date(end_date or start_date), time.max)
    events = sorted((e for e in world.state.events if e.start <= end and e.end >= start), key=lambda e: e.start)
    return dumps({"from": start_date, "to": end_date or start_date, "events": [_event_dict(e) for e in events]})


def get_event(world: World, event_id: str) -> str:
    event = next((e for e in world.state.events if e.id == event_id), None)
    if event is None:
        raise ToolError(f"No event with id '{event_id}'.")
    return dumps(_event_dict(event))


def create_event(
    world: World,
    title: str,
    start: str,
    end: str,
    attendees: list[str] | None = None,
    location: str = "",
    description: str = "",
) -> str:
    start_dt, end_dt = _parse_dt(start), _parse_dt(end)
    if end_dt <= start_dt:
        raise ToolError("Event end must be after its start.")
    event = Event(
        id=world.next_id("ev"),
        title=title,
        start=start_dt,
        end=end_dt,
        attendees=list(attendees or []),
        location=location,
        description=description,
    )
    world.state.events.append(event)
    return dumps({"created": _event_dict(event)})


def find_free_slots(world: World, day: str, duration_minutes: int = 60) -> str:
    d = _parse_date(day)
    if duration_minutes <= 0:
        raise ToolError("duration_minutes must be positive.")
    day_start, day_end = datetime.combine(d, WORK_START), datetime.combine(d, WORK_END)
    busy = sorted(
        (max(e.start, day_start), min(e.end, day_end))
        for e in world.state.events
        if e.start < day_end and e.end > day_start
    )
    slots, cursor, need = [], day_start, timedelta(minutes=duration_minutes)
    for b_start, b_end in busy:
        if b_start - cursor >= need:
            slots.append((cursor, b_start))
        cursor = max(cursor, b_end)
    if day_end - cursor >= need:
        slots.append((cursor, day_end))
    return dumps(
        {
            "day": d.isoformat(),
            "working_hours": "09:00-17:00",
            "duration_minutes": duration_minutes,
            "free_windows": [{"start": s.strftime("%H:%M"), "end": e.strftime("%H:%M")} for s, e in slots],
        }
    )


SPECS = [
    ToolSpec(
        SERVER,
        "list_events",
        "List calendar events between two dates (inclusive).",
        (
            ParamSpec("start_date", str, "First day, as YYYY-MM-DD."),
            ParamSpec("end_date", str, "Last day, as YYYY-MM-DD. Defaults to start_date.", ""),
        ),
        list_events,
    ),
    ToolSpec(
        SERVER,
        "get_event",
        "Get the details of one calendar event by its id.",
        (ParamSpec("event_id", str, "The event id, as returned by list_events."),),
        get_event,
    ),
    ToolSpec(
        SERVER,
        "create_event",
        "Create a calendar event.",
        (
            ParamSpec("title", str, "Title of the event."),
            ParamSpec("start", str, "Start time, as YYYY-MM-DDTHH:MM."),
            ParamSpec("end", str, "End time, as YYYY-MM-DDTHH:MM."),
            ParamSpec("attendees", list[str] | None, "Email addresses of attendees.", None),
            ParamSpec("location", str, "Optional location.", ""),
            ParamSpec("description", str, "Optional description.", ""),
        ),
        create_event,
    ),
    ToolSpec(
        SERVER,
        "find_free_slots",
        "Find free time windows in the user's calendar on one day, within working hours (09:00-17:00).",
        (
            ParamSpec("day", str, "The day, as YYYY-MM-DD."),
            ParamSpec("duration_minutes", int, "Minimum length of a free window, in minutes.", 60),
        ),
        find_free_slots,
    ),
]
