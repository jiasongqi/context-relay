from itertools import permutations
import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from main import AGENTS, dashboard
from hooks import handle
from relay import Ledger
from sources import turns


@pytest.mark.parametrize("source,target",list(permutations(AGENTS,2)))
def test_transfer(tmp_path,monkeypatch,source,target):
    monkeypatch.setenv("HOME",str(tmp_path))
    monkeypatch.setenv("USERPROFILE",str(tmp_path))
    subprocess.run(["git","init",str(tmp_path)],check=True)
    ledger=Ledger(tmp_path)
    note=dict(source=source,target=target,updated="1",sid="a"*24,goal="Review",progress="Checked",next_step="Test")
    monkeypatch.setattr("handoff.sessions",lambda *args:note)
    client=TestClient(dashboard(ledger,8741,tmp_path),base_url="http://localhost:8741")
    url="/bridge?source="+source
    headers={"Origin":"http://localhost:8741","X-Relay":client.get(url).json()["token"]}
    assert client.post("/bridge",json=note).status_code==403
    assert client.post("/bridge",json=dict(note,updated="0"),headers=headers).status_code==409
    receipt=client.post("/bridge",json=note,headers=headers).json()
    assert receipt["state"]=="pending"
    assert client.post("/bridge",json=note,headers=headers).status_code==409
    assert handle(ledger,source,"SessionStart")=={}
    assert client.post("/cancel",params={"target":target,"ident":receipt["id"]},headers=headers).status_code==200
    assert handle(ledger,target,"SessionStart")=={}
    client.post("/bridge",json=note,headers=headers).raise_for_status()
    cmd=[sys.executable,str(Path(__file__).with_name("hooks.py")),target,"SessionStart"]
    result=subprocess.run(cmd,input=json.dumps({"cwd":str(tmp_path)}),capture_output=True,text=True,check=True)
    assert "Checked" in str(json.loads(result.stdout))
    assert handle(ledger,target,"SessionStart")=={}
    assert client.get(url).json()["deliveries"][target]["state"]=="injected"


def test_only_visible(tmp_path):
    f=tmp_path/"turns.jsonl"
    f.write_text("\n".join(json.dumps(x) for x in [
        dict(type="USER_INPUT",content="Fix list"),
        dict(type="PLANNER_RESPONSE",content="Done",thinking="PRIVATE"),
        dict(type="GENERIC",content="PRIVATE"),
        dict(type="USER_INPUT",content="Next task token=PRIVATE")]))
    goal,progress=turns(f,"Antigravity",tmp_path)
    assert "PRIVATE" not in goal+progress
    assert "Done" in progress and "上一轮" in progress
