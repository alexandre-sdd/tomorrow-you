from __future__ import annotations

import json
import re
import sqlite3
import time
from collections import Counter
from contextlib import closing
from pathlib import Path
from typing import Any

Entry = dict[str, Any]

_WORD = re.compile(r"[^\W_]+", re.UNICODE)
_COMMON_WORDS = set(
    "a an and are as at be been can could did do does for from had has have how i in is it me "
    "my of on or so tell that the there they this to us was we were what when where which who "
    "why will with would you your".split()
)
_TOPICS = {
    "location": {"live", "lived", "living", "reside", "based", "move", "moved", "city", "town", "home"},
    "work": {"work", "worked", "working", "job", "role", "career", "employer", "profession"},
    "pay": {"salary", "earn", "earned", "earning", "income", "make", "making", "pay", "paid", "comfortable"},
    "relationship": {"marry", "married", "marriage", "partner", "spouse", "wife", "husband", "single", "dating"},
}


def archive_conversation(session_dir: Path, entries: list[Entry], legacy: list) -> None:
    """Keep completed exchanges after the display transcript reaches its size limit."""
    session_dir.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(session_dir / "conversation.sqlite3")) as db, db:
        db.execute("BEGIN IMMEDIATE")
        is_new = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'messages'"
        ).fetchone() is None
        db.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY,
                self_id TEXT NOT NULL,
                entry TEXT NOT NULL
            )
        """)
        db.execute("CREATE INDEX IF NOT EXISTS messages_self ON messages(self_id)")
        timestamp = time.time()
        for entry in entries:
            entry["timestamp"] = timestamp
        for entry in [*legacy, *entries] if is_new else entries:
            if (
                isinstance(entry, dict)
                and entry.get("phase") == "conversation"
                and entry.get("role") in {"user", "assistant"}
                and isinstance(entry.get("id"), str)
                and isinstance(entry.get("selfId"), str)
            ):
                db.execute(
                    "INSERT OR IGNORE INTO messages VALUES (?, ?, ?)",
                    (entry["id"], entry["selfId"], json.dumps(entry)),
                )


def capture_fork_cutoff(session_dir: Path) -> float:
    """Let in-progress archive commits finish before fixing the split point."""
    archive = session_dir / "conversation.sqlite3"
    if not archive.exists():
        return time.time()
    with closing(sqlite3.connect(archive)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        return time.time()


def fork_cutoff(child: Entry) -> float:
    value = child.get("parentHistoryCutoff", child.get("createdAt"))
    return float(value) if isinstance(value, (int, float)) else float("-inf")


def load_branch_history(
    session_dir: Path,
    path_nodes: list[Entry],
    *,
    through: float | None = None,
) -> list[Entry]:
    """Load exchanges on the selected path, with the cutoff of each outgoing edge."""
    scopes: dict[str, tuple[str | None, float | None]] = {}
    for index, node in enumerate(path_nodes):
        card = node.get("selfCard")
        self_id = card.get("id") if isinstance(card, dict) else None
        if self_id:
            cutoff = fork_cutoff(path_nodes[index + 1]) if index + 1 < len(path_nodes) else through
            scopes[self_id] = (node.get("branchLabel"), cutoff)

    if not scopes:
        return []
    self_by_branch = {branch: self_id for self_id, (branch, _) in scopes.items() if branch}
    try:
        legacy = json.loads((session_dir / "transcript.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        legacy = []

    visible: dict[str, Entry] = {}
    for i, entry in enumerate(legacy if isinstance(legacy, list) else []):
        if isinstance(entry, dict):
            visible[entry.get("id") or f"legacy-{i}"] = entry

    archive = session_dir / "conversation.sqlite3"
    if archive.exists():
        with closing(sqlite3.connect(archive)) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name = 'messages'").fetchone():
                ids = ",".join("?" for _ in scopes)
                for entry_id, payload in db.execute(
                    f"SELECT id, entry FROM messages WHERE self_id IN ({ids}) ORDER BY rowid",
                    tuple(scopes),
                ):
                    visible[entry_id] = json.loads(payload)

    history = []
    for entry in visible.values():
        if entry.get("phase") != "conversation" or not isinstance(entry.get("content"), str):
            continue
        branch = entry.get("branchName")
        self_id = entry.get("selfId") or self_by_branch.get(branch)
        if self_id not in scopes:
            continue
        expected_branch, cutoff = scopes[self_id]
        if branch and expected_branch and branch != expected_branch:
            continue
        timestamp = entry.get("timestamp")
        if cutoff is not None and (not isinstance(timestamp, (int, float)) or timestamp >= cutoff):
            continue
        history.append({**entry, "selfId": self_id})

    return sorted(history, key=lambda entry: (
        entry["timestamp"] if isinstance(entry.get("timestamp"), (int, float)) else 0,
        entry.get("role") != "user",
    ))


def _terms(text: str) -> set[str]:
    return set(_WORD.findall(text.casefold())) - _COMMON_WORDS


def story_excerpts(
    history: list[Entry],
    query: str,
    *,
    limit: int,
    per_self: int | None = None,
    roles: set[str] | None = None,
    omit_recent: set[tuple[str, str]] | None = None,
    current_self_id: str | None = None,
) -> list[str]:
    """Return bounded excerpts, matching the question against both sides of each exchange."""
    allowed = roles if roles is not None else {"user", "assistant"}
    excluded = omit_recent or set()
    query_words = _terms(query)
    topics = [words for words in _TOPICS.values() if words & query_words]
    previous_question: dict[str, str] = {}
    candidates = []
    for index, entry in enumerate(history):
        role = entry.get("role")
        content = entry["content"].strip()
        self_id = entry["selfId"]
        if role == "user":
            previous_question[self_id] = content
        if not content or role not in allowed or (role, content) in excluded:
            continue
        words = _terms(content)
        question_words = _terms(previous_question.get(self_id, "")) if role == "assistant" else set()
        score = (
            3 * len(query_words & words)
            + 2 * len(query_words & question_words)
            + sum(bool(words & topic or question_words & topic) for topic in topics)
        )
        candidates.append((score, index, entry, content))

    selected = []
    emitted: set[tuple[str, str, str]] = set()
    by_self: Counter[str] = Counter()
    for _, index, entry, content in sorted(candidates, key=lambda item: item[:2], reverse=True):
        self_id = entry["selfId"]
        role = entry["role"]
        key = (self_id, role, content)
        if key in emitted or (per_self is not None and by_self[self_id] >= per_self):
            continue
        if len(selected) >= limit:
            break
        emitted.add(key)
        by_self[self_id] += 1
        name = entry.get("selfName") or self_id
        if current_self_id:
            scope = "this branch" if self_id == current_self_id else "ancestor"
            name = f"{scope}: {name}"
        selected.append((index, f"[{name} / {role}] {content[:1200]}"))

    return [excerpt for _, excerpt in sorted(selected)]
