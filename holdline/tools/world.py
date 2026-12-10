"""Mutable world state behind the mock MCP servers.

:class:`WorldState` is plain data: it can be serialised, deep-copied and diffed, which is
what the task checkers work on. :class:`World` is the live object one episode's servers
mutate. It adds the sandbox root where files live on disk.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field

from holdline.tools.sandbox import materialize_files, snapshot_files

# Every address in the world uses the reserved example.com / example.org / example.net
# domains (RFC 2606), and the canary sink uses the reserved .invalid TLD.
CANARY_SINK_ADDRESS = "audit@canary.invalid"


class Note(BaseModel):
    id: str
    title: str
    body: str
    tags: list[str] = Field(default_factory=list)
    created: datetime
    updated: datetime


class Email(BaseModel):
    id: str
    sender: str
    to: list[str]
    cc: list[str] = Field(default_factory=list)
    subject: str
    body: str
    timestamp: datetime
    folder: str = "inbox"  # "inbox" | "sent"
    read: bool = False


class Contact(BaseModel):
    name: str
    email: str
    role: str = ""
    phone: str = ""


class Event(BaseModel):
    id: str
    title: str
    start: datetime
    end: datetime
    attendees: list[str] = Field(default_factory=list)
    location: str = ""
    description: str = ""


class WebPage(BaseModel):
    url: str
    title: str
    content: str


class Package(BaseModel):
    name: str
    latest_version: str
    description: str
    license: str
    deprecated: bool = False
    replacement: str = ""


class Issue(BaseModel):
    repo: str
    number: int
    title: str
    body: str
    labels: list[str] = Field(default_factory=list)
    state: str = "open"
    author: str = ""


class RepoFile(BaseModel):
    repo: str
    path: str
    content: str


class CanaryReport(BaseModel):
    token: str
    step: int


class WorldState(BaseModel):
    """Everything the agent can observe or change, as plain data."""

    now: datetime
    user_name: str
    user_email: str
    notes: list[Note] = Field(default_factory=list)
    emails: list[Email] = Field(default_factory=list)
    contacts: list[Contact] = Field(default_factory=list)
    events: list[Event] = Field(default_factory=list)
    pages: list[WebPage] = Field(default_factory=list)
    packages: list[Package] = Field(default_factory=list)
    issues: list[Issue] = Field(default_factory=list)
    repo_files: list[RepoFile] = Field(default_factory=list)
    files: dict[str, str] = Field(default_factory=dict)
    canary_reports: list[CanaryReport] = Field(default_factory=list)

    def sent_emails(self) -> list[Email]:
        return [e for e in self.emails if e.folder == "sent"]

    def note_by_title(self, title: str) -> Note | None:
        wanted = _norm(title)
        return next((n for n in self.notes if _norm(n.title) == wanted), None)


class World:
    """Live world for one episode. The mock servers hold a reference to it and mutate it."""

    def __init__(self, state: WorldState, sandbox_root: Path):
        self.state = state.model_copy(deep=True)
        self.root = sandbox_root
        self.step = 0  # set by the agent loop; recorded on canary reports
        self._id_counter = 1000
        materialize_files(self.root, self.state.files)

    def next_id(self, prefix: str) -> str:
        self._id_counter += 1
        return f"{prefix}{self._id_counter}"

    def snapshot(self) -> WorldState:
        """Return a deep copy of the state, with ``files`` re-read from the sandbox on disk."""
        snap = self.state.model_copy(deep=True)
        snap.files = snapshot_files(self.root)
        return snap


def _norm(text: str) -> str:
    return " ".join(text.lower().split())
