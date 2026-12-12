# Juno's notes: context/*.md, read only when Juno asks for one.
# The first line of each file is its one-line summary, which goes in the system prompt.
import re
from pathlib import Path

CONTEXT_DIR = Path(__file__).resolve().parents[2] / "context"
SAFE_NAME = re.compile(r"^[a-z0-9_-]+$")  # stops "../../.env" style names

SCHEMAS = [
    {"type": "function", "function": {
        "name": "notes",
        "description": "Read one of your notes by name. The available notes are listed in your instructions.",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string", "description": "e.g. event"},
        }, "required": ["name"]}}},
]


def index() -> str:
    """One line per note for the system prompt, e.g. '- event: schedule, venue, who's speaking'."""
    lines = []
    for path in sorted(CONTEXT_DIR.glob("*.md")):
        first = path.read_text().strip().splitlines()[:1]
        summary = first[0].lstrip("# ").strip() if first else ""
        lines.append(f"- {path.stem}: {summary}")
    return "\n".join(lines)


def notes(name: str) -> str:
    name = name.strip().lower().removesuffix(".md")
    path = CONTEXT_DIR / f"{name}.md"
    if not SAFE_NAME.match(name) or not path.exists():
        return f"No note called {name!r}. Available:\n{index()}"
    return path.read_text().strip()


TOOLS = {"notes": notes}
