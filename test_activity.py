import json
import sqlite3
from contextlib import closing
from activity import activity


def test_isolated_live_metadata(tmp_path):
    db = tmp_path / "sessions.db"
    project = tmp_path / "a b"
    assert activity(None, db)["state"] == "disabled"
    assert activity(project, db)["state"] == "missing"
    with closing(sqlite3.connect(db, isolation_level=None)) as writer:
        assert activity(project, db)["state"] == "unavailable"
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("""CREATE TABLE conversation_summaries(workspace_uris,title,step_count,
                       last_modified_time,status,nesting_depth,preview)""")
        uri = project.as_uri().replace(":", "%3A").replace("file%3A", "file:")
        for paths, title in [([uri], "visible"), ([uri+"2"], "private"), ([uri,uri+"2"], "mixed")]:
            writer.execute("INSERT INTO conversation_summaries VALUES (?,?,1,'2026-12-14 01:00:00+00:00','CASCADE_RUN_STATUS_RUNNING',0,'secret')",
                           (json.dumps(paths), title))
        result = activity(project, db)
        assert [s["title"] for s in result["sessions"]] == ["visible"]
        assert "secret" not in str(result)
        writer.execute("UPDATE conversation_summaries SET step_count=9")
        assert activity(project, db)["sessions"][0]["steps"] == 9
