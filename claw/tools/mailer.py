"""Email tool: hand a message to the local Go SMTP sender and report the result.

The sender (`emailer/main.go`) is a stdlib-only Go program — build it with
`go build -o claw-email-sender ./emailer` and point `CLAW_SMTP_SENDER_BIN` at the
binary. It reads one JSON message on stdin and speaks SMTP to
`CLAW_SMTP_HOST`:`CLAW_SMTP_PORT`.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess

from .base import ToolContext, ToolResult, tool


@tool(
    name="send_email",
    description=(
        "Send a plain-text email through the local SMTP server using the bundled Go "
        "sender. Use it to deliver a report or a summary the user asked to be emailed. "
        "Recipients are comma separated; the body is plain text."
    ),
    parameters={
        "type": "object",
        "properties": {
            "to": {
                "type": "string",
                "description": "Recipient address(es), comma separated.",
            },
            "subject": {"type": "string", "description": "Subject line."},
            "body": {"type": "string", "description": "Plain-text body of the email."},
        },
        "required": ["to", "subject", "body"],
    },
    category="Mail",
)
def send_email(ctx: ToolContext, to: str = "", subject: str = "", body: str = "") -> ToolResult:
    recipients = [addr.strip() for addr in (to or "").split(",") if addr.strip()]
    if not recipients:
        return ToolResult(
            "Bad arguments for send_email: 'to' needs at least one recipient.", ok=False
        )
    if not subject.strip():
        return ToolResult(
            "Bad arguments for send_email: 'subject' must not be empty.", ok=False
        )

    settings = ctx.settings
    binary = shutil.which(settings.smtp_sender_bin) or settings.smtp_sender_bin
    if not shutil.which(binary):
        return ToolResult(
            f"Mailer binary '{settings.smtp_sender_bin}' not found. Build it with "
            "`go build -o claw-email-sender ./emailer` and set CLAW_SMTP_SENDER_BIN.",
            ok=False,
        )

    payload = {
        "from": settings.smtp_from,
        "to": recipients,
        "subject": subject,
        "body": body,
    }
    env = {
        **os.environ,
        "SMTP_HOST": settings.smtp_host,
        "SMTP_PORT": str(settings.smtp_port),
        "SMTP_USER": settings.smtp_user,
        "SMTP_PASS": settings.smtp_pass,
    }
    try:
        proc = subprocess.run(
            [binary],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            timeout=settings.smtp_timeout,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return ToolResult(
            f"Email send timed out after {settings.smtp_timeout:.0f}s "
            f"({settings.smtp_host}:{settings.smtp_port}).",
            ok=False,
        )
    except OSError as exc:
        return ToolResult(f"Could not run the mailer binary: {exc}", ok=False)

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        return ToolResult(f"Email send failed: {detail}", ok=False)

    return ToolResult(
        f"Email sent to {', '.join(recipients)} — {subject}",
        data={"to": recipients, "subject": subject, "server": f"{settings.smtp_host}:{settings.smtp_port}"},
    )
