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
        if agent == "Codex":
            assert args[1:-1] == ["--no-daemon", "--disable", "hooks"]
        else:
            assert args[1:-1] == (["-i"] if agent == "Antigravity" else [])
        assert note["goal"] in args[-1]
        kw.pop("creationflags")
        return popen([sys.executable,"-c","import pathlib,sys; pathlib.Path('received').write_text(sys.argv[1],encoding='utf8')",args[-1]],**kw)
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
    assert not handoff.inbox(ledger,agent,take=True)
