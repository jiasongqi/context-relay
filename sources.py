"""Read bounded, visible conversational turns from the selected local checkout."""
import hashlib
import json
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from activity import local_path


def key(path):
    return os.path.normcase(os.path.normpath(str(path).removeprefix("\\\\?\\")))


def clean(value):
    text = re.sub(r"(?is)<(?:environment_details|environment_context|system-reminder|ide_opened_file|additional_metadata)\b.*", "", value)
    text = re.sub(r"(?is)-----BEGIN [^-]*PRIVATE KEY-----.*", "[redacted]", text)
    text = re.sub(r"(?i)(?:bearer\s+|(?:password|passwd|secret|token|api[_-]?key|密码|密钥)\s*['\"]?[:=]\s*['\"]?)[^\n]+|(?:sk-|ghp_|github_pat_)\S+|\w+://\S+:\S+@\S+", "[redacted]", text)
    return text.strip()


def turns(file, agent, root):
    user = reply = previous = ""
    with file.open("rb") as stream:
        stream.seek(max(0, file.stat().st_size - 4_000_000))
        if stream.tell():
            stream.readline()
        for line in stream:
            try:
                row = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            if not isinstance(row, dict):
                continue
            if agent == "Codex":
                if row.get("type") != "event_msg":
                    continue
                data = row.get("payload") or {}
                role = {"user_message":"user","agent_message":"assistant"}.get(data.get("type"))
                if data.get("phase") == "commentary":
                    continue
                value = data.get("message")
            elif agent == "Claude Code":
                if key(row.get("cwd", "")) != key(root) or row.get("isMeta") or row.get("isSidechain"):
                    continue
                role = row.get("type")
                value = (row.get("message") or {}).get("content")
                if isinstance(value, list):
                    value = "\n".join(b["text"] for b in value if isinstance(b, dict) and b.get("type") == "text")
            else:
                role = {"USER_INPUT":"user","PLANNER_RESPONSE":"assistant"}.get(row.get("type"))
                value = row.get("content")
            if not role or not isinstance(value, str) or not value.strip():
                continue
            value = clean(value)
            if role == "user" and value:
                previous = reply or previous
                user, reply = value, ""
            elif role == "assistant" and value:
                reply = value
    return user[:700], reply[-1500:] if reply else ("上一轮回复，最新请求尚无可用回复 · " + previous[-1200:] if previous else "")


def index(root, agent, home):
    if agent == "Claude Code":
        folder = home / ".claude/projects" / re.sub(r"[^a-zA-Z0-9]", "-", str(root))
        for file in sorted(folder.glob("*.jsonl"), key=lambda p:p.stat().st_mtime, reverse=True)[:12]:
            if not file.is_symlink():
                yield file, "", datetime.fromtimestamp(file.stat().st_mtime, timezone.utc).isoformat()
        return
    codex = agent == "Codex"
    base = home / (".codex" if codex else ".gemini/antigravity")
    db = base / ("state_5.sqlite" if codex else "conversation_summaries.db")
    if not db.is_file():
        return
    with closing(sqlite3.connect(db.as_uri()+"?mode=ro", uri=True, timeout=0.5)) as conn:
        conn.execute("PRAGMA trusted_schema=OFF")
        if codex:
            for cwd, path, title, stamp in conn.execute("SELECT cwd,rollout_path,title,updated_at FROM threads WHERE archived=0 ORDER BY updated_at DESC LIMIT 500"):
                if key(cwd) == key(root):
                    file = Path(path).resolve()
                    if file.is_relative_to((base/"sessions").resolve()) and file.suffix == ".jsonl":
                        yield file, title, datetime.fromtimestamp(stamp, timezone.utc).isoformat()
        else:
            for ident, uris, title, stamp in conn.execute("SELECT conversation_id,workspace_uris,title,last_modified_time FROM conversation_summaries WHERE nesting_depth=0 ORDER BY last_modified_time DESC LIMIT 500"):
                if not re.fullmatch(r"[a-fA-F0-9-]{36}",ident):
                    continue
                paths = json.loads(uris)
                if isinstance(paths,list) and len(paths)==1 and local_path(paths[0]) == key(root):
                    file = (base/"brain"/ident/".system_generated/logs/transcript.jsonl").resolve()
                    if file.is_relative_to((base/"brain").resolve()):
                        yield file, title, stamp.replace(" ","T",1)


def sessions(root, agent, selected=None, home=None):
    result = []
    for file, title, stamp in index(root, agent, home or Path.home()):
        sid = hashlib.sha256(str(file).encode()).hexdigest()[:24]
        if selected and sid != selected:
            continue
        goal = progress = ""
        if file.is_file() and (selected or agent == "Claude Code"):
            goal, progress = turns(file, agent, root)
        if agent == "Claude Code" and not (goal or progress):
            continue
        title = clean(title or goal or progress)[:90]
        if selected:
            lines = [x.strip(" -*") for x in progress.splitlines() if x.strip()]
            next_step = next((x for x in reversed(lines) if re.search(r"下一步|待验证|尚未|未完成|待办|TODO|next step",x,re.I)), "")
            return dict(goal=(goal or title)[:500], progress=progress, next_step=next_step[:500],
                        updated=stamp, source=agent, sid=sid)
        result.append(dict(sid=sid,title=title or "未命名会话",updated=stamp))
        if len(result)==5:
            break
    if selected:
        raise ValueError("Session unavailable")
    return result
