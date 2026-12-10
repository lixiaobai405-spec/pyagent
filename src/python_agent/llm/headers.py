"""Per-client overrides for SDK headers inherited from the process."""

import os


def named_model_headers(env_name, credential, omit):
    blocked = ("Api-Key", "X-Api-Key", "Proxy-Authorization", "Cookie", "OpenAI-Organization", "OpenAI-Project")
    headers = dict.fromkeys(blocked, omit)
    headers["Authorization"] = f"Bearer {credential}"
    overrides = {name.lower(): value for name, value in headers.items()}
    # The SDK first merges by exact spelling, so override every spelling of
    # each affected header before its case-insensitive request merge.
    for line in os.environ.get(env_name, "").split("\n"):
        name, separator, _ = line.partition(":")
        name = name.strip()
        normalized = name.lower()
        if separator and normalized in overrides:
            headers[name] = overrides[normalized]
    return headers
