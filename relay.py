"""Local, repository-scoped handoff ledger."""
import hashlib
import json
import os
import sqlite3
import subprocess
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Agent = Literal["Codex", "Claude Code", "Antigravity"]


class Note(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    task: str = Field(pattern=r"^[a-zA-Z0-9_.-]{1,80}$")
    goal: str = Field(min_length=1, max_length=500)
    progress: str = Field(min_length=1, max_length=4000)
    next_step: str = Field(min_length=1, max_length=2000)
    evidence: str = Field(default="", max_length=2000)
    files: list[str] = Field(default_factory=list, max_length=50)
    version: int = Field(ge=0)


class Ledger:
    def __init__(self, repo, db=None):
        self.root = Path(repo).resolve(strict=True)
        self.root = Path(self.git("rev-parse", "--show-toplevel")).resolve()
        self.scope = os.path.normcase(self.git("rev-parse", "--path-format=absolute", "--git-common-dir"))
        self.db = Path(db or Path.home() / ".context-relay" / "ledger.sqlite")
        self.db.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(self.connect()) as con:
            con.execute("""CREATE TABLE IF NOT EXISTS notes (
                scope TEXT, task TEXT, version INTEGER, body TEXT,
                PRIMARY KEY(scope, task, version))""")

    def connect(self):
        return sqlite3.connect(self.db, isolation_level=None)

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.root), *args],
                                       text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=5, stderr=subprocess.DEVNULL).strip()

    def digest(self, name):
        path = Path(name)
        if not name or path.anchor or ".." in path.parts or ".git" in [p.lower() for p in path.parts] or ":" in name:
            raise ValueError("Use a repository-relative file path")
        file = (self.root / path).resolve()
        if not file.is_relative_to(self.root) or not file.is_file() or file.stat().st_size > 8388608:
            raise ValueError("Expected a workspace file up to 8 MiB")
        return hashlib.sha256(file.read_bytes()).hexdigest()

    def save(self, agent: Agent, note: Note):
        if note.files and not note.evidence:
            raise ValueError("Describe what was verified for these files")
        try:
            head = self.git("rev-parse", "--verify", "HEAD")
        except subprocess.CalledProcessError:
            head = None
        record = dict(note.model_dump(), agent=agent, commit=head,
                      branch=self.git("branch", "--show-current") or "HEAD",
                      recorded=datetime.now(timezone.utc).isoformat(),
                      hashes={f: self.digest(f) for f in note.files})
        record["version"] += 1
        with closing(self.connect()) as con:
            con.execute("BEGIN IMMEDIATE")
            latest = con.execute("SELECT MAX(version) FROM notes WHERE scope=? AND task=?",
                                 (self.scope, note.task)).fetchone()[0] or 0
            if latest != note.version:
                raise ValueError(f"Conflict: read version {latest} before updating")
            con.execute("INSERT INTO notes VALUES (?,?,?,?)",
                        (self.scope, note.task, latest + 1, json.dumps(record)))
            con.commit()
        return self.review(record)

    def review(self, record):
        changed = []
        for name, digest in record.pop("hashes").items():
            try:
                if self.digest(name) == digest:
                    continue
            except (ValueError, OSError, RuntimeError):
                pass
            changed.append(name)
        state = "changed" if changed else "unchanged" if record["files"] else "unknown"
        return dict(record, changed=changed, state=state)

    def read(self, task=None, limit=100):
        query = "SELECT body FROM notes WHERE scope=? "
        args = [self.scope]
        if task is None:
            query += "AND rowid IN (SELECT MAX(rowid) FROM notes WHERE scope=? GROUP BY task)"
            args.append(self.scope)
        else:
            query += "AND task=?"
            args.append(task)
        with closing(self.connect()) as con:
            rows = con.execute(query + " ORDER BY rowid DESC LIMIT ?", [*args, limit]).fetchall()
        return [self.review(json.loads(row[0])) for row in rows]



