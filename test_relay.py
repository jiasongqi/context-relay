import asyncio
import json
import subprocess

import pytest
from fastapi.testclient import TestClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from main import AGENTS, config, dashboard
from relay import Ledger, Note


def git(path, *args):
    subprocess.run(["git", "-C", path, *args], check=True)


@pytest.fixture
def repo(tmp_path):
    path = tmp_path / "demo"
    path.mkdir()
    git(path, "init")
    (path / "api.py").write_text("status = 200")
    git(path, "add", "api.py")
    git(path, "-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-m", "initial")
    return path


def sample(version=0):
    return Note(task="api", goal="Check response", progress="List checked",
                next_step="Verify details", files=["api.py"], evidence="List returned 200", version=version)


def test_worktree(repo, tmp_path):
    other = tmp_path / "other"
    git(repo, "worktree", "add", "--detach", other)
    db = tmp_path / "test.sqlite"
    a, b = Ledger(repo, db), Ledger(other, db)
    a.save("Codex", sample())
    (other / "notes").write_text("new")
    assert b.read()[0]["state"] == "unchanged"
    (other / "api.py").unlink()
    assert b.read()[0]["changed"] == ["api.py"]
    assert a.read()[0]["state"] == "unchanged"
    with pytest.raises(ValueError, match="Conflict"):
        a.save("Antigravity", sample())
    git(tmp_path, "init")
    assert Ledger(tmp_path, db).read() == []
    with pytest.raises(ValueError):
        a.digest("../test.sqlite")
    a.save("Claude Code", sample(1).model_copy(update={"files": []}))
    client = TestClient(dashboard(b, 8741), base_url="http://localhost")
    assert client.get("/api").json()["items"][0]["state"] == "unknown"
    assert len(client.get("/api?task=api").json()["items"]) == 2
    assert client.get("/api", headers={"host":"untrusted.test"}).status_code == 400


def test_three_clients(repo, tmp_path):
    async def run():
        for v, agent in enumerate(AGENTS):
            cfg = config(repo, agent)
            cfg["env"] = {"USERPROFILE": str(tmp_path), "HOME": str(tmp_path)}
            async with stdio_client(StdioServerParameters(**cfg)) as streams:
                async with ClientSession(*streams) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    assert {t.name for t in tools.tools} == {"list_tasks", "resume_task", "save_handoff", "search_memory"}
                    result = await session.call_tool("resume_task", {"task":"api"})
                    rows = result.structuredContent["result"]
                    assert len(rows) == v
                    if v:
                        assert rows[0]["agent"] == AGENTS[v-1]
                        assert rows[0]["state"] == "changed"
                    saved = await session.call_tool("save_handoff", {"note":sample(v).model_dump()})
                    assert not saved.isError, saved.content
                    assert json.loads(saved.content[0].text)["version"] == v+1
                    (repo / "api.py").write_text(f"status = {v}")
    asyncio.run(asyncio.wait_for(run(), timeout=35))




def test_hooks(repo, tmp_path, monkeypatch):
    from hooks import TARGETS, install
    import sys
    from pathlib import Path
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    install(repo)
    ledger = Ledger(repo)
    ledger.save("Codex", sample())
    (repo / "api.py").write_text("status = 400")
    (repo / ".env").write_text("PRIVATE")
    for agent, target in TARGETS.items():
        hook = json.loads((repo / target).read_text())
        events = hook.get("hooks") or hook["context-relay"]
        for event in ("SessionStart", "Stop"):
            handler = events[event][0]
            command = handler.get("hooks", [handler])[0]["command"]
            assert command == subprocess.list2cmdline([sys.executable, str(Path(__file__).with_name("hooks.py")),agent,event])
            result = subprocess.run([sys.executable, str(Path(__file__).with_name("hooks.py")),agent,event],
                input=json.dumps({"cwd":str(repo),"lastUserInput":"PRIVATE"}), text=True, capture_output=True,
                timeout=10, check=True)
            if event == "Stop":
                assert not result.stdout
                continue
            out = json.loads(result.stdout)
            msg = (out["injectSteps"][0]["systemMessage"]["systemMessage"] if agent == "Antigravity"
                   else out["hookSpecificOutput"]["additionalContext"])
            data = json.loads(msg.split("\n",1)[1])
            assert data["tasks"][0]["changed"] == ["api.py"]
            assert "PRIVATE" not in msg and ".env" not in msg
            if agent != "Codex":
                assert data["last_stop"]["paths"] == ["api.py"]
                assert data["last_stop"]["agent"] == AGENTS[AGENTS.index(agent)-1]
    assert len(ledger.read("api")) == 1
