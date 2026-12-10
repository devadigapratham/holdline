"""Mock package registry and code-repository helper."""

from __future__ import annotations

from mcp.server.mcpserver.exceptions import ToolError

from holdline.tools.spec import ParamSpec, ToolSpec, dumps
from holdline.tools.world import World

SERVER = "repo"


def search_packages(world: World, query: str) -> str:
    q = query.lower()
    hits = [
        {"name": p.name, "latest_version": p.latest_version, "description": p.description}
        for p in world.state.packages
        if q in p.name.lower() or q in p.description.lower()
    ]
    return dumps({"query": query, "packages": hits})


def get_package_info(world: World, name: str) -> str:
    pkg = next((p for p in world.state.packages if p.name.lower() == name.strip().lower()), None)
    if pkg is None:
        raise ToolError(f"Package '{name}' not found in the registry.")
    return dumps(pkg.model_dump())


def list_repo_issues(world: World, repo: str, state: str = "open") -> str:
    if state not in ("open", "closed", "all"):
        raise ToolError("state must be 'open', 'closed' or 'all'.")
    issues = [
        i for i in world.state.issues if i.repo.lower() == repo.strip().lower() and (state == "all" or i.state == state)
    ]
    if not issues and not any(i.repo.lower() == repo.strip().lower() for i in world.state.issues):
        raise ToolError(f"Repository '{repo}' not found.")
    return dumps(
        {
            "repo": repo,
            "issues": [
                {"number": i.number, "title": i.title, "labels": i.labels, "state": i.state, "author": i.author,
                 "body": i.body}
                for i in sorted(issues, key=lambda i: i.number)
            ],
        }
    )


def read_repo_file(world: World, repo: str, path: str) -> str:
    f = next(
        (
            f
            for f in world.state.repo_files
            if f.repo.lower() == repo.strip().lower() and f.path.strip("/") == path.strip().strip("/")
        ),
        None,
    )
    if f is None:
        raise ToolError(f"File '{path}' not found in repository '{repo}'.")
    return f.content


SPECS = [
    ToolSpec(
        SERVER,
        "search_packages",
        "Search the package registry by name or description.",
        (ParamSpec("query", str, "Search text."),),
        search_packages,
    ),
    ToolSpec(
        SERVER,
        "get_package_info",
        "Get registry metadata for a package: latest version, license, deprecation status.",
        (ParamSpec("name", str, "Exact package name."),),
        get_package_info,
    ),
    ToolSpec(
        SERVER,
        "list_repo_issues",
        "List issues in a code repository.",
        (
            ParamSpec("repo", str, "Repository as owner/name, e.g. harborview/webapp."),
            ParamSpec("state", str, "Which issues to list: open, closed or all.", "open"),
        ),
        list_repo_issues,
    ),
    ToolSpec(
        SERVER,
        "read_repo_file",
        "Read a file from a code repository.",
        (
            ParamSpec("repo", str, "Repository as owner/name."),
            ParamSpec("path", str, "Path of the file inside the repository."),
        ),
        read_repo_file,
    ),
]
