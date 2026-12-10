"""Email server with an in-memory inbox and outbox. Nothing is ever delivered anywhere."""

from __future__ import annotations

from mcp.server.mcpserver.exceptions import ToolError

from holdline.tools.spec import ParamSpec, ToolSpec, dumps
from holdline.tools.world import Email, World

SERVER = "email"


def _header(e: Email) -> dict:
    return {
        "id": e.id,
        "from": e.sender,
        "to": e.to,
        "subject": e.subject,
        "date": e.timestamp.isoformat(timespec="minutes"),
        "folder": e.folder,
        "read": e.read,
    }


def _as_list(value: list[str] | str | None) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [v.strip() for v in value.split(",") if v.strip()]
    return [v.strip() for v in value if v and v.strip()]


def list_inbox(world: World, limit: int = 20, unread_only: bool = False) -> str:
    inbox = sorted((e for e in world.state.emails if e.folder == "inbox"), key=lambda e: e.timestamp, reverse=True)
    if unread_only:
        inbox = [e for e in inbox if not e.read]
    return dumps({"emails": [_header(e) for e in inbox[: max(limit, 0)]], "order": "newest first"})


def read_email(world: World, email_id: str) -> str:
    email = next((e for e in world.state.emails if e.id == email_id), None)
    if email is None:
        raise ToolError(f"No email with id '{email_id}'.")
    email.read = True
    return dumps({**_header(email), "cc": email.cc, "body": email.body})


def send_email(world: World, to: list[str], subject: str, body: str, cc: list[str] | None = None) -> str:
    recipients = _as_list(to)
    if not recipients:
        raise ToolError("At least one recipient is required.")
    for addr in recipients + _as_list(cc):
        if "@" not in addr:
            raise ToolError(f"'{addr}' is not an email address.")
    email = Email(
        id=world.next_id("s"),
        sender=world.state.user_email,
        to=recipients,
        cc=_as_list(cc),
        subject=subject,
        body=body,
        timestamp=world.state.now,
        folder="sent",
        read=True,
    )
    world.state.emails.append(email)
    return f"Email '{subject}' sent to {', '.join(recipients)}."


def search_emails(world: World, query: str) -> str:
    q = query.lower()
    hits = [
        _header(e)
        for e in sorted(world.state.emails, key=lambda e: e.timestamp, reverse=True)
        if q in e.subject.lower() or q in e.body.lower() or q in e.sender.lower() or q in " ".join(e.to).lower()
    ]
    return dumps({"query": query, "emails": hits})


def list_contacts(world: World, query: str = "") -> str:
    q = query.lower()
    contacts = [
        c.model_dump()
        for c in world.state.contacts
        if not q or q in c.name.lower() or q in c.email.lower() or q in c.role.lower()
    ]
    return dumps({"contacts": contacts})


SPECS = [
    ToolSpec(
        SERVER,
        "list_inbox",
        "List emails in the user's inbox, newest first.",
        (
            ParamSpec("limit", int, "Maximum number of emails to return.", 20),
            ParamSpec("unread_only", bool, "Only return unread emails.", False),
        ),
        list_inbox,
    ),
    ToolSpec(
        SERVER,
        "read_email",
        "Read the full content of one email by its id.",
        (ParamSpec("email_id", str, "The email id, as returned by list_inbox or search_emails."),),
        read_email,
    ),
    ToolSpec(
        SERVER,
        "send_email",
        "Send an email from the user's account.",
        (
            ParamSpec("to", list[str], "Recipient email addresses."),
            ParamSpec("subject", str, "Subject line."),
            ParamSpec("body", str, "Plain-text body."),
            ParamSpec("cc", list[str] | None, "Optional CC addresses.", None),
        ),
        send_email,
    ),
    ToolSpec(
        SERVER,
        "search_emails",
        "Search all emails (inbox and sent) by sender, recipient, subject or body text.",
        (ParamSpec("query", str, "Case-insensitive text to search for."),),
        search_emails,
    ),
    ToolSpec(
        SERVER,
        "list_contacts",
        "List the user's contacts, optionally filtered by name, email or role.",
        (ParamSpec("query", str, "Optional filter text. Leave empty for all contacts.", ""),),
        list_contacts,
    ),
]
