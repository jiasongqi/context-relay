import json
import secrets
import launcher
import subprocess
import sys
from pathlib import Path
from contextlib import closing
from datetime import datetime, timezone
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, Field

from relay import Agent, Ledger
from sources import sessions, key, clean


class Transfer(BaseModel):
    source: Agent
    target: Agent
    sid: str = Field(pattern="^[a-f0-9]{24}$")
    updated: str
    goal: str = Field(min_length=1, max_length=500)
    progress: str = Field(max_length=1800)
    next_step: str = Field(min_length=1, max_length=800)


def inbox(ledger, target, *, send=None, take=False, cancel=None, start=None, ended=None):
    identity = (key(ledger.root), target)
    with closing(ledger.connect()) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS deliveries (
            checkout TEXT, target TEXT, body TEXT, PRIMARY KEY(checkout,target))""")
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT body FROM deliveries WHERE checkout=? AND target=?",identity).fetchone()
        current = json.loads(row[0]) if row else None
        pending = current and current["state"] == "pending"
        process = None
        if send:
            if pending or (current and current["state"]=="started") or send.target != target or send.source == target:
                raise ValueError("Invalid or occupied destination")
            current = dict(send.model_dump(), state="pending", id=secrets.token_hex(8),
                           queued=datetime.now(timezone.utc).isoformat(),
                           branch=ledger.git("branch","--show-current") or "HEAD")
        elif ended:
            ident, pid, code = ended
            if not current or current["id"] != ident or current.get("pid") != pid:
                return None
            current.update(state="exited" if code == 0 else "failed", exit_code=code)
        elif start:
            if not current or start != current["id"] or current["state"] not in ("pending","failed","launch_error"):
                raise ValueError("Delivery changed")
        elif take:
            if not pending:
                return None
            current.update(state="injected", delivered=datetime.now(timezone.utc).isoformat())
        elif cancel:
            if not current or current["state"] not in ("pending","failed","launch_error") or cancel != current["id"]:
                raise ValueError("Delivery changed")
            current.update(state="cancelled")
        else:
            return current
        if start:
            try:
                process = launcher.launch(ledger,current)
                current.update(state="started",pid=process.pid,started=datetime.now(timezone.utc).isoformat(),error="")
            except (OSError,RuntimeError,subprocess.SubprocessError) as exc:
                current.update(state="launch_error",error=str(exc)[:200])
        db.execute("INSERT OR REPLACE INTO deliveries VALUES (?,?,?)",(*identity,json.dumps(current)))
        db.commit()
        if process:
            launcher.observe(ledger,current,process)
        return current


def routes(app, root, agents, port):
    ledger = Ledger(root)
    secret = secrets.token_urlsafe(32)

    def quote(value):
        mark = chr(39)
        return mark + str(value).replace(mark,mark*2) + mark

    cli = quote(Path(__file__).resolve().with_name("main.py"))
    commands = {a: f"& {quote(sys.executable)} {cli} receive --repo {quote(root)} --agent {quote(a)}" for a in agents}

    @app.get("/bridge")
    def bridge(source: Agent, sid: str = ""):
        from fastapi.responses import JSONResponse
        try:
            data = sessions(root, source, sid)
        except (OSError, ValueError):
            raise HTTPException(404, "会话已变化，请刷新")
        return JSONResponse(dict(data=data, commands=commands, token=secret, project=root.name,
            deliveries={a:inbox(ledger,a) for a in agents}),headers={"Cache-Control":"no-store"})

    def verify(request):
        if request.headers.get("origin") not in (f"http://127.0.0.1:{port}",f"http://localhost:{port}") or request.headers.get("x-relay") != secret:
            raise HTTPException(403)

    @app.post("/bridge")
    def dispatch(request: Request, item: Transfer, launch: bool=False):
        verify(request)
        try:
            original = sessions(root,item.source,item.sid)
            if original["updated"] != item.updated:
                raise HTTPException(409,"源会话已更新，请重新预览")
            for field in ("goal","progress","next_step"):
                setattr(item,field,clean(getattr(item,field)))
            if not item.goal or not item.next_step:
                raise HTTPException(422,"请填写目标和下一步")
            return inbox(ledger,item.target,send=item,start=launch)
        except ValueError:
            raise HTTPException(409,"接手方已有待接任务或会话已变化")

    @app.post("/start")
    def start(request: Request, target: Agent, ident: str):
        verify(request)
        try:
            return inbox(ledger,target,start=ident)
        except ValueError:
            raise HTTPException(409,"任务已启动或状态已变化")

    @app.post("/cancel")
    def cancel(request: Request, target: Agent, ident: str):
        verify(request)
        try:
            return inbox(ledger,target,cancel=ident)
        except ValueError:
            raise HTTPException(409,"交接状态已变化")
