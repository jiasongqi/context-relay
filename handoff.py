import json
import secrets
import launcher
import workbench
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
    model: str = workbench.DEFAULT
    updated: str
    goal: str = Field(min_length=1, max_length=500)
    progress: str = Field(max_length=1800)
    next_step: str = Field(min_length=1, max_length=800)


def inbox(ledger, target, *, send=None, take=False, cancel=None, start=None, ended=None, update=None, message=None, model=None):
    identity = (key(ledger.root), target)
    with closing(ledger.connect()) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS deliveries (
            checkout TEXT, target TEXT, body TEXT, PRIMARY KEY(checkout,target))""")
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT body FROM deliveries WHERE checkout=? AND target=?",identity).fetchone()
        current = json.loads(row[0]) if row else None
        if current and current["state"]=="started" and current["id"] not in workbench.active and not ended and not update:
            current.update(state="interrupted",error="旧终端或服务已断开。请确认原任务已停止，再继续。")
        pending = current and current["state"] == "pending"
        process = None
        if send:
            if pending or (current and current["state"]=="started") or send.target != target or send.source == target:
                raise ValueError("Invalid or occupied destination")
            current = dict(send.model_dump(), state="pending", id=secrets.token_hex(8),
                           queued=datetime.now(timezone.utc).isoformat(),
                           branch=ledger.git("branch","--show-current") or "HEAD")
        elif update:
            ident,pid,kind,text=update
            if not current or current["id"]!=ident or current.get("pid")!=pid:
                return
            workbench.event(current,kind,text)
            if kind=="error":
                current["error"]=text
        elif ended:
            ident, pid, code, stopped = ended
            if not current or current["id"] != ident or current.get("pid") != pid:
                return None
            current.update(state="stopped" if stopped else "exited" if code == 0 else "failed", exit_code=code)
        elif start:
            if not current or start != current["id"] or current["state"] not in ("pending","failed","launch_error","interrupted","stopped","exited"):
                raise ValueError("Delivery changed")
        elif take:
            if not pending:
                return None
            current.update(state="injected", delivered=datetime.now(timezone.utc).isoformat())
        elif cancel:
            if not current or current["state"] not in ("pending","failed","launch_error","interrupted","stopped","exited") or cancel != current["id"]:
                raise ValueError("Delivery changed")
            current.update(state="cancelled")
        else:
            return current
        if start:
            if not current.get("model"):
                current["model"]=workbench.DEFAULT
            if model:
                current["model"]=model
            if message:
                workbench.event(current,"user",message)
            try:
                process = launcher.launch(ledger,current)
                current.update(state="started",pid=process.pid,started=datetime.now(timezone.utc).isoformat(),error="")
            except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as exc:
                current.update(state="launch_error",error=str(exc)[:200])
        db.execute("INSERT OR REPLACE INTO deliveries VALUES (?,?,?)",(*identity,json.dumps(current)))
        if process:
            workbench.active[current["id"]]=process
        db.commit()
        if process:
            workbench.watch(ledger,current,process)
        return current


def routes(app, root, agents, port):
    ledger = Ledger(root)
    secret = secrets.token_urlsafe(32)

    def quote(value):
        mark = chr(39)
        return mark + str(value).replace(mark,mark*2) + mark

    cli = quote(Path(__file__).resolve().with_name("main.py"))
    commands = {a: f"& {quote(sys.executable)} {cli} receive --repo {quote(root)} --agent {quote(a)}" for a in agents}

    @app.get("/room")
    def room():
        from fastapi.responses import JSONResponse
        return JSONResponse(dict(project=root.name, token=secret,models=workbench.models(),
            deliveries={a:inbox(ledger,a) for a in agents}),headers={"Cache-Control":"no-store"})

    @app.post("/stop")
    def stop(request:Request, target:Agent, ident:str):
        verify(request)
        current=inbox(ledger,target)
        if not current or ident!=current["id"] or not workbench.stop(ident):
            raise HTTPException(409,"进程已结束")
        return {"ok":True}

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
    def start(request: Request, target: Agent, ident: str, body: dict | None=None):
        body=body or {}
        message=body.get("message","")
        model=body.get("model")
        if not isinstance(message,str) or len(message)>2400 or (model and model not in workbench.models()):
            raise HTTPException(422,"请检查模型和消息长度")
        verify(request)
        try:
            return inbox(ledger,target,start=ident,message=message.strip(),model=model)
        except ValueError:
            raise HTTPException(409,"任务已启动或状态已变化")

    @app.post("/cancel")
    def cancel(request: Request, target: Agent, ident: str):
        verify(request)
        try:
            return inbox(ledger,target,cancel=ident)
        except ValueError:
            raise HTTPException(409,"交接状态已变化")
