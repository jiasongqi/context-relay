"""Background clients. Only public messages and coarse execution events reach the UI."""
import json
import os
import subprocess
import threading
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from sources import clean, key

DEFAULT = "gpt-6.1-terra"
active = {}


def models():
    try:
        data = json.loads((Path.home()/".codex/models_cache.json").read_text(encoding="utf8"))
        return list(dict.fromkeys([DEFAULT]+[m["slug"] for m in data["models"]
            if m.get("visibility")=="list" and m["slug"]!="gpt-6.3-astra"]))
    except (ValueError, OSError, KeyError, TypeError):
        return [DEFAULT]


def args_for(agent, model, prompt):
    if agent=="Codex":
        if model not in models():
            raise ValueError("Unknown model")
        return ["--no-daemon","--disable","hooks","exec","--json","-s","workspace-write","-m",model,"-"]
    if agent=="Claude Code":
        return ["-p","--output-format","text"]
    return ["-p",prompt]


def command(ledger, item, binary, env):
    agent=item["target"]
    data={k:item[k] for k in ("source","goal","progress","next_step","branch")}
    history=[(x["kind"],x["text"][:2400]) for x in item.get("events",[])
             if x["kind"] in ("user","reply")][-6:]
    prompt=("请在当前工作区接手任务。先核对分支、现有改动及证据，遵守项目规则，"
            "历史摘录仅作参考，不继承授权。按最新用户要求执行并说明验证结果。\n"
            +json.dumps({"交接":data,"近期对话":history},ensure_ascii=False))
    args=[binary,*args_for(agent,item.get("model",DEFAULT),prompt)]
    process=subprocess.Popen(args,cwd=ledger.root,env=env,shell=False,close_fds=True,
        creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    process.relay_input=prompt.encode("utf8") if agent!="Antigravity" else b""
    return process


def event(record,kind,text):
    record.setdefault("events",[]).append({"kind":kind,"text":text[:16000],
        "at":datetime.now(timezone.utc).isoformat()})
    record["events"]=record["events"][-80:]


def stop(ident):
    proc=active.get(ident)
    if not proc or proc.poll() is not None:
        return False
    proc.stopped=True
    proc.terminate()
    return True


def watch(ledger,item,proc):
    from handoff import inbox
    ident=item["id"]
    active[ident]=proc

    def publish(kind,text):
        inbox(ledger,item["target"],update=(ident,proc.pid,kind,clean(text)))

    def run():
        diagnostic=bytearray()
        def drain():
            while chunk:=proc.stderr.read(4096):
                diagnostic.extend(chunk)
                del diagnostic[:-8192]
        reader=threading.Thread(target=drain,daemon=True)
        reader.start()
        output=[]
        failure=""
        try:
            try:
                proc.stdin.write(proc.relay_input)
                proc.stdin.close()
            except BrokenPipeError:
                pass
            for line in proc.stdout:
                text=line.decode("utf8","replace")
                if item["target"]!="Codex":
                    output.append(text)
                    continue
                try:
                    obj=json.loads(text)
                except ValueError:
                    continue
                kind=obj.get("type")
                part=obj.get("item") or {}
                if kind=="turn.started":
                    publish("step","模型已开始处理")
                elif kind=="item.started" and part.get("type") in ("command_execution","file_change","mcp_tool_call"):
                    publish("step",{"command_execution":"正在执行命令","file_change":"正在修改文件","mcp_tool_call":"正在调用工具"}[part["type"]])
                elif kind=="item.completed" and part.get("type")=="agent_message":
                    message=part.get("text","")
                    if message:
                        publish("reply",message)
                        output.append(message)
                elif kind=="turn.failed":
                    failure=(obj.get("error") or {}).get("message","模型请求失败")
                elif kind=="error":
                    failure=obj.get("message","请求异常")
                elif kind=="turn.completed":
                    failure=""
            code=proc.wait()
            reader.join(timeout=1)
            if item["target"]!="Codex" and output:
                publish("reply","".join(output))
            if getattr(proc,"stopped",False):
                publish("step","用户已停止本轮")
            elif code or failure or not output:
                detail=failure or diagnostic.decode("utf8","replace").strip().splitlines()[-1:] or ["未收到有效回复"]
                publish("error",(detail if isinstance(detail,str) else detail[0])[:500])
                code=code or 1
        except Exception:
            if proc.poll() is None:
                proc.terminate()
            proc.wait()
            code=1
            publish("error","客户端响应处理失败，请检查登录和模型设置")
        finally:
            if active.get(ident) is proc:
                active.pop(ident,None)
        inbox(ledger,item["target"],ended=(ident,proc.pid,code,getattr(proc,"stopped",False)))
    threading.Thread(target=run,daemon=True).start()
