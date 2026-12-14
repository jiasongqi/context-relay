import json
import secrets
import re
import launcher
import library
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
    review: bool = False
    model: str = workbench.DEFAULT
    updated: str
    goal: str = Field(min_length=1, max_length=500)
    progress: str = Field(max_length=1800)
    next_step: str = Field(min_length=1, max_length=800)


def inbox(ledger, target, *, send=None, take=False, cancel=None, start=None, ended=None, update=None, message=None, model=None, parent=None, reset=False):
    review=None
    identity = (key(ledger.root), target)
    with closing(ledger.connect()) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS deliveries (
            checkout TEXT, target TEXT, body TEXT, PRIMARY KEY(checkout,target))""")
        db.execute("""CREATE TABLE IF NOT EXISTS archives (
            checkout TEXT, id TEXT, body TEXT, PRIMARY KEY(checkout,id))""")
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
            if current:
                db.execute("INSERT OR REPLACE INTO archives VALUES (?,?,?)",
                           (identity[0],current["id"],json.dumps(current)))
            current = dict(send.model_dump(), state="pending", id=secrets.token_hex(8),
                           queued=datetime.now(timezone.utc).isoformat(),
                           branch=ledger.git("branch","--show-current") or "HEAD")
            if parent and parent.get("review_target"):
                current["review_only"]=True
            current["task_id"]=parent.get("task_id",parent["id"]) if parent else current["id"]
            if parent:
                current["previous"]=parent["id"]
        elif update:
            ident,pid,kind,text=update
            if not current or current["id"]!=ident or current.get("pid")!=pid:
                return
            if kind=="native" and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{5,100}",text):
                current["native"]=text
            elif kind=="usage":
                usage=json.loads(text)
                if isinstance(usage,dict):
                    current["usage"]={k:v for k,v in usage.items() if type(v) is int and "token" in k.lower()}
            elif kind!="native":
                workbench.event(current,kind,text)
            if kind=="error":
                current["error"]=text
        elif ended:
            ident, pid, code, stopped = ended
            if not current or current["id"] != ident or current.get("pid") != pid:
                return None
            current["lessons"]=workbench.lessons(current)
            current["finished"]=datetime.now(timezone.utc).isoformat()
            current.update(state="stopped" if stopped else "exited" if code == 0 else "failed", exit_code=code)
            library.record(db,ledger,current)
            if current.pop("review",False) and target!="Codex" and current["state"]=="exited":
                result=next((x["text"] for x in reversed(current.get("events",[])) if x["kind"]=="reply"),"")
                if result:
                    review=Transfer(source=target,target="Codex",sid=current["sid"],updated=current["finished"],
                        goal=current["goal"],progress=result[-1800:],next_step="只读复核上游结果，检查证据和遗漏，报告发现及待核验项。禁止写入或发布。")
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
            if reset:
                current.pop("native",None)
            current.pop("finished",None)
            current["instruction"]=message or ""
            current["resumed"]=bool(current.get("native"))
            current.pop("usage",None)
            current.pop("exit_code",None)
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
        if review:
            try:
                child=inbox(ledger,"Codex",send=review,start=True,parent=dict(current,review_target=True))
                status="已转交 Codex 只读复核" if child["state"]=="started" else "复核启动失败，请查看 Codex"
            except ValueError:
                status="Codex 正忙，未启动自动复核，请稍后手动转交"
            inbox(ledger,target,update=(current["id"],current["pid"],"step",status))
        return current


def routes(app, root, agents, port, allow_sessions=True):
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
        deliveries={a:inbox(ledger,a) for a in agents}
        for d in deliveries.values():
            if d and "lessons" not in d:
                d["lessons"]=workbench.lessons(d)
        return JSONResponse(dict(project=root.name, token=secret,models=workbench.models(),
            deliveries=deliveries),headers={"Cache-Control":"no-store"})

    @app.get("/archive")
    def archive(ident: str=""):
        from fastapi.responses import JSONResponse
        inbox(ledger,"Codex")
        with closing(ledger.connect()) as db:
            rows=db.execute("SELECT body FROM archives WHERE checkout=? AND (?='' OR id=?) ORDER BY rowid DESC LIMIT 100",
                            (key(root),ident,ident))
            data=[json.loads(row[0]) for row in rows]
        return JSONResponse(data if ident else [{k:d.get(k) for k in ("id","task_id","target","goal","queued")} for d in data],
                            headers={"Cache-Control":"no-store"})

    @app.post("/forward")
    def forward(request: Request, source: Agent, target: Agent, ident: str, body: dict):
        verify(request)
        d=inbox(ledger,source)
        if not d or d["id"]!=ident or d["state"] not in ("exited","stopped","failed","interrupted","launch_error"):
            raise HTTPException(409,"来源任务已变化，请重新核对")
        try:
            note=Transfer(source=source,target=target,sid=d["sid"],updated=d["queued"],
                          goal=clean(d["goal"]),progress=clean(body["progress"]),next_step=clean(body["next_step"]))
            if not note.next_step.strip():
                raise ValueError()
            return inbox(ledger,target,send=note,start=True,parent=d)
        except (KeyError,ValueError,TypeError,AttributeError):
            raise HTTPException(409,"请检查内容长度和目标客户端是否空闲")

    @app.post("/stop")
    def stop(request:Request, target:Agent, ident:str):
        verify(request)
        current=inbox(ledger,target)
        if not current or ident!=current["id"] or not workbench.stop(ident):
            raise HTTPException(409,"进程已结束")
        return {"ok":True}

    @app.get("/bridge")
    def bridge(source: Agent, sid: str = ""):
        if not allow_sessions:
            raise HTTPException(404)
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

    library.routes(app,ledger,verify,agents)

    @app.get("/tasks")
    def tasks():
        current=[d for a in agents if (d:=inbox(ledger,a))]
        with closing(ledger.connect()) as db:
            older=[json.loads(r[0]) for r in db.execute(
                "SELECT body FROM archives WHERE checkout=? ORDER BY rowid DESC LIMIT 100",(key(root),))]
        grouped={}
        for d in sorted(current+older,key=lambda x:x["queued"],reverse=True):
            tid=d.get("task_id",d["id"])
            group=grouped.setdefault(tid,dict(id=tid,goal=d["goal"],steps=[],candidates=[]))
            group["steps"].append(dict(id=d["id"],target=d["target"],source=d["source"],
                state=d["state"],queued=d["queued"],archived=d in older))
            for line in d.get("lessons",workbench.lessons(d)):
                if line not in group["candidates"]:
                    group["candidates"].append(line)
        return list(grouped.values())

    @app.post("/bridge")
    def dispatch(request: Request, item: Transfer, launch: bool=False):
        verify(request)
        if not allow_sessions:
            raise HTTPException(404)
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
            return inbox(ledger,target,start=ident,message=message.strip(),model=model,reset=body.get("reset") is True)
        except ValueError:
            raise HTTPException(409,"任务已启动或状态已变化")

    @app.post("/cancel")
    def cancel(request: Request, target: Agent, ident: str):
        verify(request)
        try:
            return inbox(ledger,target,cancel=ident)
        except ValueError:
            raise HTTPException(409,"交接状态已变化")
