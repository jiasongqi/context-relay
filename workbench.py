"""Background clients. Only public messages and coarse execution events reach the UI."""
import json
import re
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


def git_context(ledger, item):
    # Only read fixed Git metadata. Never evaluate free-form task instructions.
    try:
        head = ledger.git("rev-parse","--short","HEAD")
        branch = ledger.git("branch","--show-current") or "HEAD"
        status = ledger.git("--no-optional-locks","status","--porcelain","-uno",
                            "--ignore-submodules=all")
        summary = [f"分支 {branch} · HEAD {head} · 已跟踪文件变更 {len(status.splitlines())} 项（不含子模块）"]
        refs = re.findall(r"(?<![\w/-])origin/[\w./-]{1,120}", item["next_step"]+" "+item["progress"])
        for ref in list(dict.fromkeys(refs))[:4]:
            if ".." in ref or ref.endswith("/"):
                continue
            full = "refs/remotes/" + ref
            rows = ledger.git("for-each-ref","--format=%(refname) %(objectname:short)",full)
            oid = next((r.split()[-1] for r in rows.splitlines() if r.startswith(full+" ")),None)
            summary.append(ref+" · "+(oid or "本地无匹配引用，远端未核实"))
        return "\n".join(summary)
    except (OSError,subprocess.SubprocessError):
        return "未取得本地 Git 状态，请单独核对"


def command(ledger, item, binary, env):
    agent=item["target"]
    data={k:item[k] for k in ("source","goal","progress","next_step","branch")}
    data["local_git"]=git_context(ledger,item)
    event(item,"step",data["local_git"])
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

    def finish_after_grace():
        try:
            proc.wait(timeout=12)
        except subprocess.TimeoutExpired:
            if proc.poll() is None:
                proc.finished_turn=True
                proc.terminate()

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
                elif kind=="item.started" and part.get("type") not in ("reasoning","agent_message"):
                    publish("step","正在调用本地工具")
                elif kind=="item.completed" and part.get("type") in ("command_execution","mcp_tool_call","file_change","dynamic_tool_call"):
                    failed=part.get("status")=="failed" or part.get("exit_code") not in (0,None)
                    publish("step","工具返回失败" if failed else "工具已返回结果")
                elif kind=="item.completed" and part.get("type")=="agent_message":
                    message=part.get("text","")
                    if message:
                        publish("reply",message)
                        output.append(message)
                elif kind=="turn.failed":
                    failure=(obj.get("error") or {}).get("message","模型请求失败")
                elif kind=="error":
                    failure=obj.get("message","请求异常")
                    publish("step","请求异常，等待客户端处理")
                elif kind=="turn.completed":
                    failure=""
                if kind in ("turn.completed","turn.failed"):
                    publish("finalizing","回复结束，正在释放客户端" if kind=="turn.completed" else "请求失败，正在释放客户端")
                    # A descendant can hold stdout open after the terminal event.
                    finish_after_grace()
                    break
            code=proc.wait()
            if getattr(proc,"finished_turn",False):
                code=0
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
