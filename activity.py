"""Optional local dashboard bridge. Never read previews or conversation bodies."""
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.parse import unquote, urlsplit


def local_path(uri):
    parsed = urlsplit(uri)
    if parsed.scheme != "file" or parsed.netloc:
        return None
    path = unquote(parsed.path)
    if os.name == "nt" and path.startswith("/"):
        path = path[1:]
    return os.path.normcase(os.path.normpath(path))


def activity(workspace, database=None):
    if not workspace:
        return {"state": "disabled", "sessions": []}
    db = database or Path.home() / ".gemini" / "antigravity" / "conversation_summaries.db"
    key = os.path.normcase(os.path.normpath(str(workspace)))
    response = {"project": Path(workspace).name, "state": "ready", "sessions": []}
    if not db.is_file():
        return dict(response, state="missing")
    try:
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=0.4)) as conn:
            conn.execute("PRAGMA trusted_schema=OFF")
            rows = conn.execute("""SELECT workspace_uris, title, step_count, last_modified_time, status
                FROM conversation_summaries WHERE nesting_depth=0
                ORDER BY last_modified_time DESC LIMIT 500""")
            for uris, title, steps, updated, status in rows:
                try:
                    paths = json.loads(uris)
                    if not isinstance(paths, list) or len(paths) != 1 or local_path(paths[0]) != key:
                        continue
                except (ValueError, TypeError, AttributeError):
                    continue
                response["sessions"].append(dict(title=title[:160], steps=steps,
                    updated=updated.replace(" ", "T", 1), status=status.removeprefix("CASCADE_RUN_STATUS_")))
                if len(response["sessions"]) == 5:
                    break
    except sqlite3.Error:
        return dict(response, state="unavailable", sessions=[])
    return response
