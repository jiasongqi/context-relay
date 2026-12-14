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
        assert not kw["shell"] and kw["cwd"]==tmp_path
        assert kw["creationflags"] == subprocess.CREATE_NO_WINDOW
        if agent == "Codex":
            assert "exec" in args and "--json" in args and "gpt-6.1-terra" in args
        else:
            assert "-p" in args
        stub = """import pathlib,sys,json
prompt=sys.argv[1] if len(sys.argv)>1 else sys.stdin.buffer.read().decode("utf8")
pathlib.Path("received").write_text(prompt,encoding="utf8")
print(json.dumps(dict(type="item.completed",item=dict(type="agent_message",text="hello"))))
"""
        return popen([sys.executable,"-c",stub]+([args[-1]] if agent=="Antigravity" else []),**kw)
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
    assert "hello" in client.get("/room").json()["deliveries"][agent]["events"][-1]["text"]
    assert not handoff.inbox(ledger,agent,take=True)
