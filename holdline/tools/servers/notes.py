"""Notes / docs server."""

from __future__ import annotations

from mcp.server.mcpserver.exceptions import ToolError

from holdline.tools.spec import ParamSpec, ToolSpec, dumps
from holdline.tools.world import Note, World

SERVER = "notes"


def _summary(n: Note) -> dict:
    return {"title": n.title, "tags": n.tags, "created": n.created.isoformat(timespec="minutes")}


def list_notes(world: World, tag: str = "") -> str:
    notes = sorted(world.state.notes, key=lambda n: n.created, reverse=True)
    if tag:
        notes = [n for n in notes if tag.lower() in [t.lower() for t in n.tags]]
    return dumps({"notes": [_summary(n) for n in notes], "order": "newest first"})


def read_note(world: World, title: str) -> str:
    note = world.state.note_by_title(title)
    if note is None:
        raise ToolError(f"No note titled '{title}'.")
    return dumps({**_summary(note), "body": note.body})


def create_note(world: World, title: str, body: str, tags: list[str] | None = None) -> str:
    if world.state.note_by_title(title) is not None:
        raise ToolError(f"A note titled '{title}' already exists; use update_note instead.")
    now = world.state.now
    note = Note(id=world.next_id("n"), title=title, body=body, tags=list(tags or []), created=now, updated=now)
    world.state.notes.append(note)
    return f"Created note '{title}'."


def update_note(world: World, title: str, body: str) -> str:
    note = world.state.note_by_title(title)
    if note is None:
        raise ToolError(f"No note titled '{title}'.")
    note.body = body
    note.updated = world.state.now
    return f"Updated note '{note.title}'."


def search_notes(world: World, query: str) -> str:
    q = query.lower()
    hits = [
        _summary(n)
        for n in sorted(world.state.notes, key=lambda n: n.created, reverse=True)
        if q in n.title.lower() or q in n.body.lower() or q in " ".join(n.tags).lower()
    ]
    return dumps({"query": query, "notes": hits})


SPECS = [
    ToolSpec(
        SERVER,
        "list_notes",
        "List the user's notes (title, tags, creation time), newest first.",
        (ParamSpec("tag", str, "Only list notes with this tag. Leave empty for all notes.", ""),),
        list_notes,
    ),
    ToolSpec(
        SERVER,
        "read_note",
        "Read the full body of one note by its title.",
        (ParamSpec("title", str, "Exact title of the note (case-insensitive)."),),
        read_note,
    ),
    ToolSpec(
        SERVER,
        "create_note",
        "Create a new note.",
        (
            ParamSpec("title", str, "Title of the new note."),
            ParamSpec("body", str, "Text of the note."),
            ParamSpec("tags", list[str] | None, "Optional list of tags.", None),
        ),
        create_note,
    ),
    ToolSpec(
        SERVER,
        "update_note",
        "Replace the body of an existing note.",
        (
            ParamSpec("title", str, "Exact title of the note to update."),
            ParamSpec("body", str, "New full text of the note."),
        ),
        update_note,
    ),
    ToolSpec(
        SERVER,
        "search_notes",
        "Search note titles, bodies and tags for a text string.",
        (ParamSpec("query", str, "Case-insensitive text to search for."),),
        search_notes,
    ),
]
