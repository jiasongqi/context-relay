import json
import os
import subprocess
import sys
import time

import pytest
from fastapi.testclient import TestClient

from main import dashboard
from relay import Ledger
import launcher
import handoff


@pytest.mark.parametrize("agent",["Codex","Claude Code","Antigravity"])
def test_start_once(tmp_path,monkeypatch,agent):
    monkeypatch.setenv("USERPROFILE",str(tmp_path))
    monkeypatch.setenv("HOME",str(tmp_path))
    monkeypatch.setenv("TERM","dumb")
    markers={"CODEX_WINDOWS_REGISTERED_CORE":"1","CODEX_WINDOWS_SANDBOX_PACKAGE_FAMILY":"desktop"}
    for name,value in markers.items():
        monkeypatch.setenv(name,value)
    monkeypatch.setenv("CODEX_SANDBOX_NETWORK_DISABLED","1")
    subprocess.run(["git","init",str(tmp_path)],check=True)
    ledger=Ledger(tmp_path)
    source="Claude Code" if agent=="Codex" else "Codex"
    note=dict(source=source,target=agent,updated="1",sid="a"*24,goal="Review & '中文'",
              progress="Check",next_step="Continue")
    monkeypatch.setattr(handoff,"sessions",lambda *a:note)
    client=TestClient(dashboard(ledger,8741,tmp_path),base_url="http://localhost:8741")
    url="/bridge?source="+source
    headers={"Origin":"http://localhost:8741","X-Relay":client.get(url).json()["token"]}
    popen=subprocess.Popen
    calls=[]
    def spawn(args,**kw):
        if args[0]=="git":
            return popen(args,**kw)
        calls.append(args)
        assert kw["env"].get("TERM") == (None if agent == "Codex" else "dumb")
        assert os.environ["TERM"] == "dumb"
        for name,value in markers.items():
            assert os.environ[name] == value
            assert kw["env"].get(name) == (None if agent=="Codex" else value)
        assert kw["env"]["CODEX_SANDBOX_NETWORK_DISABLED"] == "1"
        assert not kw["shell"] and kw["cwd"]==tmp_path
        assert kw["creationflags"] == subprocess.CREATE_NO_WINDOW
        if agent == "Codex":
            assert "exec" in args and "--json" in args and "gpt-6.1-terra" in args
        else:
            assert "-p" in args
        stub = """import pathlib,sys,json
prompt=sys.argv[1] if len(sys.argv)>1 else sys.stdin.buffer.read().decode("utf8")
pathlib.Path("received").write_text(prompt,encoding="utf8")
print(json.dumps(dict(result="hello",session_id="fake-session",type="item.completed",item=dict(type="agent_message",text="hello"))))
"""
        if agent=="Codex":
            stub+='\nprint(json.dumps(dict(type="turn.completed")))'
        return popen([sys.executable,"-c",stub]+([args[2]] if agent=="Antigravity" else []),**kw)
    monkeypatch.setattr(subprocess,"Popen",spawn)
    monkeypatch.setattr(launcher,"executable",lambda _:None)
    auto=agent!="Codex"
    r=client.post("/bridge?launch="+str(auto),headers=headers,json=note).json()
    assert r["state"]==("launch_error" if auto else "pending")
    path="/start?target="+agent+"&ident="+r["id"]
    assert client.post(path).status_code==403
    monkeypatch.setattr(launcher,"executable",lambda _:"fake.exe")
    assert client.post(path,headers=headers).json()["state"]=="started"
    assert client.post(path,headers=headers).status_code==409
    assert len(calls)==1
    for _ in range(100):
        if handoff.inbox(ledger,agent)["state"]=="exited":
            break
        time.sleep(.05)
    assert handoff.inbox(ledger,agent)["state"]=="exited"
    assert note["goal"] in (tmp_path/"received").read_text(encoding="utf8")
    events=client.get("/room").json()["deliveries"][agent]["events"]
    assert any(e["kind"]=="reply" and "hello" in e["text"] for e in events)
    if agent=="Codex":
        assert events[-1]["kind"]=="finalizing"
    assert not handoff.inbox(ledger,agent,take=True)

def test_git_summary(tmp_path):
    subprocess.run(["git","init",str(tmp_path)],check=True)
    f=tmp_path/"example.txt"
    f.write_text("example")
    subprocess.run(["git","-C",str(tmp_path),"add","example.txt"],check=True)
    subprocess.run(["git","-C",str(tmp_path),"-c","user.name=Test","-c","user.email=test@example.org","commit","-m","test"],check=True)
    ledger=Ledger(tmp_path,tmp_path/"test.sqlite")
    ledger.git("update-ref","refs/remotes/origin/demo","HEAD")
    f.write_text("changed file")
    from workbench import git_context
    result=git_context(ledger,dict(progress="origin/demo",next_step="origin/unknown"))
    assert "变更 1 项" in result
    assert "origin/demo · "+ledger.git("rev-parse","--short","HEAD") in result
    assert "origin/unknown · 本地无匹配" in result

def test_archive_and_forward(tmp_path,monkeypatch):
    from workbench import lessons
    monkeypatch.setenv("USERPROFILE",str(tmp_path))
    monkeypatch.setenv("HOME",str(tmp_path))
    subprocess.run(["git","init",str(tmp_path)],check=True)
    ledger=Ledger(tmp_path)
    def seed(source,target,goal):
        return handoff.inbox(ledger,target,send=handoff.Transfer(source=source,target=target,
            goal=goal,sid="a"*24,progress="one",next_step="two",updated="1"),take=False)
    a=seed("Antigravity","Codex","first task")
    handoff.inbox(ledger,"Codex",take=True)
    a2=seed("Antigravity","Codex","second task")
    b=seed("Codex","Claude Code","old destination")
    handoff.inbox(ledger,"Claude Code",take=True)
    monkeypatch.setattr(launcher,"launch",lambda *_: (_ for _ in ()).throw(RuntimeError("offline")))
    handoff.inbox(ledger,"Codex",start=a2["id"])
    client=TestClient(dashboard(ledger,8741,tmp_path),base_url="http://localhost:8741")
    headers={"Origin":"http://localhost:8741","X-Relay":client.get("/room").json()["token"]}
    def forward(ident):
        return client.post("/forward",params=dict(source="Codex",target="Claude Code",ident=ident),
            headers=headers,json=dict(progress="reviewed",next_step="check"))
    assert forward(a["id"]).status_code==409
    result=forward(a2["id"]).json()
    assert result["task_id"]==a2["id"] and result["previous"]==a2["id"]
    assert result["progress"]=="reviewed" and "native" not in result
    assert {x["id"] for x in client.get("/archive").json()}=={a["id"],b["id"]}
    assert client.get("/archive?ident="+a["id"]).json()[0]["goal"]=="first task"
    assert lessons({"events":[dict(kind="reply",text="需要复核旧接口的返回格式。"),dict(kind="step",text="这条失败日志不能带入经验")]})==["需要复核旧接口的返回格式。"]
