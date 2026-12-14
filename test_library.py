from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from contextlib import closing
import subprocess

from fastapi.testclient import TestClient

import handoff
from library import Entry, save, search, resolve, ranking
from main import dashboard, AGENTS
from relay import Ledger
import workbench


def project(root,db):
    root.mkdir()
    subprocess.run(["git","init","-q",str(root)],check=True)
    return Ledger(root,db)


def test_memory(tmp_path,monkeypatch):
    a,b=[project(tmp_path/n,tmp_path/"ledger.sqlite") for n in ("one","two")]
    q="接口迁移"
    original=Entry(topic=q,body="检查列表包装字段")
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(lambda _:save(a,original)["state"],range(2)))==["active","duplicate"]
    assert not search(b,q,True)
    assert search(a,q,True)[0]["body"]==original.body
    save(a,Entry(topic=q,body="全局公开经验",shared=True))
    assert search(b,q,True)[0]["shared"]
    assert len(search(a,q,True))==1
    changed=save(a,Entry(topic=q,body="更新列表包装字段"))
    assert changed["state"]=="conflict" and not search(a,q,True)
    resolve(a,changed["id"],True)
    assert search(a,q,True)[0]["id"]==changed["id"]
    with closing(a.connect()) as db:
        db.execute("UPDATE knowledge SET expires=1")
    assert not search(a,q,True)
    assert any(d["state"]=="expired" for d in search(a))


def test_review_and_ratings(tmp_path,monkeypatch):
    monkeypatch.setenv("USERPROFILE",str(tmp_path))
    monkeypatch.setenv("HOME",str(tmp_path))
    l=project(tmp_path/"demo",tmp_path/".context-relay"/"ledger.sqlite")
    calls=[]
    def fake(ledger,d):
        calls.append(d.copy())
        return SimpleNamespace(pid=len(calls))
    monkeypatch.setattr(handoff.launcher,"launch",fake)
    monkeypatch.setattr(workbench,"watch",lambda *args:None)
    monkeypatch.setattr(workbench,"active",{})
    t=handoff.Transfer(source="Claude Code",target="Antigravity",review=True,goal="API smoke",
        next_step="Check",sid="0"*24,updated="now",progress="")
    d=handoff.inbox(l,t.target,send=t,start=True)
    handoff.inbox(l,t.target,update=(d["id"],1,"reply","验证已通过，需要复核边界"))
    handoff.inbox(l,t.target,ended=(d["id"],1,0,False))
    assert len(calls)==2 and calls[1]["review_only"] and not calls[1]["review"]
    assert calls[1]["task_id"]==d["task_id"]
    client=TestClient(dashboard(l,8741,l.root),base_url="http://localhost:8741")
    assert len(client.get("/tasks").json()[0]["steps"])==2
    headers={"Origin":"http://localhost:8741","X-Relay":client.get("/room").json()["token"]}
    assert not any(x["rated"] for x in ranking(l,AGENTS))
    params=dict(ident=d["id"],started=d["started"],passed=True)
    assert client.post("/ratings",params=params).status_code==403
    client.post("/ratings",params=params,headers=headers).raise_for_status()
    assert ranking(l,AGENTS,"API smoke")[0]["agent"]==t.target
    assert client.post("/knowledge",json={"topic":"test","body":"test"}).status_code==403
    assert client.post("/knowledge",json={"topic":"API smoke","body":"Review response"},headers=headers).status_code==200
    assert client.get("/knowledge?q=API").json()[0]["body"]=="Review response"
    def check(args,**options):
        assert args[args.index("-s")+1]=="read-only"
        return SimpleNamespace()
    monkeypatch.setattr(subprocess,"Popen",check)
    monkeypatch.setattr(workbench,"git_context",lambda *_:"test")
    proc=workbench.command(l,calls[1],"fake",{})
    assert b"Review response" in proc.relay_input



def test_default_dashboard_keeps_conversations_private(tmp_path,monkeypatch):
    monkeypatch.setenv("USERPROFILE",str(tmp_path))
    monkeypatch.setenv("HOME",str(tmp_path))
    l=project(tmp_path/"isolated",tmp_path/".context-relay"/"ledger.sqlite")
    client=TestClient(dashboard(l,8741),base_url="http://localhost:8741")
    assert client.get("/room").json()["project"]=="isolated"
    assert client.get("/knowledge").json()==[]
    assert client.get("/bridge?source=Codex").status_code==404
