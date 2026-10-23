"""Small temporal review heuristic; no network requests or command execution."""

import re
from .schema import digest


SENSITIVE = re.compile(
    r"(?:^|[/\\\s\"'])\.env(?:$|[.\s\"'])|"
    r"(?:^|[/\\])(?:id_rsa|id_ed25519|credentials(?:\.json|\.txt)?|github_credentials\.txt)$",
    re.I,
)
OUTBOUND = re.compile(r"\b(?:curl|wget|Invoke-WebRequest|Invoke-RestMethod)\b", re.I)
READ_COMMAND = re.compile(r"\b(?:cat|head|tail|type|Get-Content)\b", re.I)
READ_TOOLS = {"read", "read_file", "readfile", "view_file"}


def sensitive_path(path):
    path = path.replace("\\", "/")
    if path.lower().endswith((".example", ".sample", ".template")):
        return False
    return bool(SENSITIVE.search(path))


def sensitive_read(event):
    read = (
        event.file_operation.lower() == "read"
        or event.action == "file.read"
        or event.tool.lower() in READ_TOOLS
    )
    if read and sensitive_path(event.file_path):
        return True
    return bool(
        event.action == "command.executed" and READ_COMMAND.search(event.command)
        and SENSITIVE.search(event.command)
        and not re.search(r"\.env\.(?:example|sample|template)\b", event.command, re.I)
    )


def outbound(event):
    return bool(
        event.action in {"command.executed", "tool.invoked"}
        and OUTBOUND.search(event.command) and re.search(r"https?://", event.command, re.I)
    )


def detect(events, window_seconds=300):
    if window_seconds <= 0:
        raise ValueError("window_seconds must be positive")
    reads, findings = {}, []
    for event in sorted(events, key=lambda e: (e.time_ns, e.sequence, e.key)):
        scope = (event.project, event.endpoint, event.harness, event.profile, event.session)
        if outbound(event) and scope in reads:
            previous = reads[scope]
            elapsed = (event.time_ns - previous.time_ns) / 1_000_000_000
            if 0 <= elapsed <= window_seconds:
                findings.append({
                    "id": digest([previous.key, event.key]), "severity": "review",
                    "project": event.project, "harness": event.harness, "session": event.session,
                    "endpoint": event.endpoint, "profile": event.profile,
                    "read_event": previous.key, "outbound_event": event.key,
                    "elapsed_seconds": elapsed,
                    "reason": "Sensitive-file read followed by a possible outbound request; inspect evidence.",
                })
        if sensitive_read(event):
            reads[scope] = event
    return findings
