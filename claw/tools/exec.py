from __future__ import annotations

import os
import subprocess
import sys

from .base import PRIVILEGED, ToolContext, ToolResult, tool

_ENV = {
    "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
    "HOME": "/tmp",
    "LANG": "C.UTF-8",
    "PYTHONIOENCODING": "utf-8",
    "MPLBACKEND": "Agg",
}


@tool(
    name="run_python",
    description=(
        "Execute a self-contained Python snippet in the workspace (pandas, duckdb, matplotlib, pypdf "
        "are installed). stdout and stderr are returned. Use it for calculations, cleaning, joins or "
        "anything the dedicated tools cannot express. Keep it under ~100 lines."
    ),
    parameters={
        "type": "object",
        "properties": {
            "code": {
                "type": "string",
                "description": "Python source code. Relative paths resolve to workspace/data.",
            },
        },
        "required": ["code"],
    },
    category="Execution",
)
def run_python(ctx: ToolContext, code: str) -> ToolResult:
    timeout = ctx.settings.python_timeout
    try:
        proc = subprocess.run(
            [sys.executable, "-c", code],
            cwd=str(ctx.workspace),
            env=_ENV,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return ToolResult(f"Python timed out after {timeout}s.", ok=False)
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    # drop the trailing user-code traceback noise when there is useful output
    if err and "Traceback" in err and out:
        err = err.splitlines()[-1]
    parts = []
    if out:
        parts.append(out)
    if err:
        parts.append(f"[stderr]\n{err}")
    if not parts:
        parts.append("(no output — assign a variable and print() it)")
    status = "ok" if proc.returncode == 0 else f"exit code {proc.returncode}"
    return ToolResult(
        "\n".join(parts),
        ok=proc.returncode == 0,
        data={"returncode": proc.returncode, "status": status},
    )


@tool(
    name="run_shell",
    description=(
        "Run a shell command in the workspace. Requires explicit user approval. "
        "Prefer run_python for anything data-related; use this only for system tasks "
        "(e.g. listing directories, converting files with CLI tools)."
    ),
    parameters={
        "type": "object",
        "properties": {"command": {"type": "string"}},
        "required": ["command"],
    },
    risk=PRIVILEGED,
    category="Execution",
)
def run_shell(ctx: ToolContext, command: str) -> ToolResult:
    timeout = ctx.settings.shell_timeout
    banned = ("rm -rf /", "mkfs", ":(){", "dd if=/dev/zero", "> /dev/sda")
    for bad in banned:
        if bad in command:
            return ToolResult(
                f"Refusing to run obviously destructive command: {command}", ok=False
            )
    try:
        proc = subprocess.run(
            command,
            shell=True,
            cwd=str(ctx.workspace),
            env=_ENV,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return ToolResult(f"Command timed out after {timeout}s.", ok=False)
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    body = "\n".join(p for p in (out, err) if p) or "(no output)"
    return ToolResult(
        body, ok=proc.returncode == 0, data={"returncode": proc.returncode}
    )
