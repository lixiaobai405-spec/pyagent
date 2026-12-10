"""Limit the text that can reach a trace or the terminal."""

import os
import re


SENSITIVE_NAME = r"(?:api[-_]?key|auth[-_]?token|access[-_]?token|refresh[-_]?token|password|passwd|secret|authorization|cookie|private[-_]?key|credential)"
SENSITIVE_ENV = re.compile(rf"(?i)(?:{SENSITIVE_NAME}|(?:^|_)(?:token|key)$)")
SENSITIVE_LINE = re.compile(
    rf"(?i)(?:{SENSITIVE_NAME}[\w-]*[\s`'\"\]]*[:=]|--[\w-]*{SENSITIVE_NAME}(?:\s|=)|"
    r"\b(?:bearer\s+\S+|sk-[\w-]{12,}|gh[pousr]_[\w-]{12,}|github_pat_[\w-]+|tvly-[\w-]+|"
    r"BEGIN [A-Z ]*PRIVATE KEY|[a-z][a-z0-9+.-]*://[^\s/@]+:[^\s/@]+@)|"
    r"\b(?:token|key)\s*[:=]\s*['\"]?[^\s'\"]{8,})"
)
PRIVATE_SOURCE = re.compile(
    rf"(?i)(?:\benv:\s*|\benviron(?:ment)?\b|\bprintenv\b|\bset(?:\s*$|\s*\|)|"
    rf"\$env:|\.env(?=\b|[._])|\.npmrc\b|\.netrc\b|\.ssh\b|\bid_(?:rsa|ed25519)\b|{SENSITIVE_NAME})"
)
TERMINAL_ESCAPE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|.)")


def visible_text(value):
    value = TERMINAL_ESCAPE.sub("", value)
    return "".join(ch for ch in value if ch in "\n\t" or ch.isprintable())


class TracePrivacy:
    def __init__(self, secrets=(), *, process_environment=False):
        if process_environment:
            secrets = (*secrets, *(value for name, value in os.environ.items() if SENSITIVE_ENV.search(name)))
        self.secrets = sorted({value for value in secrets if value}, key=len, reverse=True)
        self.visible_secrets = sorted({visible_text(value) for value in self.secrets} - {""},
                                      key=len, reverse=True)

    def text(self, value, limit=500):
        if not isinstance(value, str):
            return ""
        for secret in self.secrets:
            value = value.replace(secret, "[已脱敏]")
        value = visible_text(value)
        for secret in self.visible_secrets:
            value = value.replace(secret, "[已脱敏]")
        parts = ["[已隐藏敏感行]" if SENSITIVE_LINE.search(line) else line for line in value.split("\n")]
        value = "\n".join(parts)
        return value if limit is None or len(value) <= limit else value[:limit] + "…"

    def private_command(self, command):
        if not isinstance(command, str):
            return False
        clean = visible_text(command)
        return bool(PRIVATE_SOURCE.search(clean) or SENSITIVE_LINE.search(clean)
                    or any(secret in clean for secret in self.visible_secrets))
