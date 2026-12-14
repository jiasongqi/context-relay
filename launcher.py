"""Start a background agent with a reviewed handoff, without invoking a shell."""
import os
from pathlib import Path
import shutil
import subprocess

from sources import key

NAMES = {"Codex": "codex", "Claude Code": "claude", "Antigravity": "agy"}


def executable(agent):
    name = NAMES[agent]
    if os.name != "nt":
        return shutil.which(name)
    paths = [Path(p) for p in os.get_exec_path() if Path(p).is_absolute()]
    if agent == "Antigravity":
        paths += [Path.home() / ".local/bin", Path.home() / ".context-relay/bin"]
    for folder in paths:
        binary = folder / (name + ".exe")
        if binary.is_file():
            return str(binary)
        if agent == "Claude Code":
            native = folder / "node_modules/@anthropic-ai/claude-code/bin/claude.exe"
            if native.is_file():
                return str(native)
    return None


def launch(ledger, item):
    agent = item["target"]
    binary = executable(agent)
    if not binary or os.name != "nt":
        raise RuntimeError("未找到 Windows 客户端 " + NAMES[agent] + ".exe")
    if key(ledger.root) != key(ledger.git("rev-parse", "--show-toplevel")):
        raise RuntimeError("工作区已变化，请重新打开看板")
    env = os.environ.copy()
    # A standalone CLI cannot use the registered desktop Core provisioning channel.
    if agent == "Codex":
        for marker in ("CODEX_WINDOWS_REGISTERED_CORE", "CODEX_WINDOWS_SANDBOX_PACKAGE_FAMILY"):
            env.pop(marker, None)
    if agent == "Codex" and env.get("TERM", "").strip().lower() == "dumb":
        env.pop("TERM")
    for var in ("CODEX_THREAD_ID", "CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT"):
        env.pop(var, None)
    env["CONTEXT_RELAY_LAUNCH"] = item["id"]
    from workbench import command
    return command(ledger, item, binary, env)
