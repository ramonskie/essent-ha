"""Cookie header parsing (stdlib only, so it can be tested without HA)."""

from __future__ import annotations

import json
from http.cookies import CookieError, SimpleCookie


def parse_cookies(raw: str) -> list[tuple[str, str]]:
    """Accept a Cookie header, a tokens.json map or a storage_state list."""
    raw = (raw or "").strip()
    if not raw:
        return []

    if raw[0] in "[{":
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if isinstance(data, dict):
            cookies = data.get("cookies")
            if isinstance(cookies, list):
                data = cookies
            else:
                return [(str(k), str(v)) for k, v in data.items()]
        if isinstance(data, list):
            return [
                (str(item["name"]), str(item["value"]))
                for item in data
                if isinstance(item, dict)
                and item.get("name")
                and item.get("value") is not None
            ]

    jar = SimpleCookie()
    try:
        jar.load(raw)
        return [(name, morsel.value) for name, morsel in jar.items()]
    except CookieError:
        pass

    pairs: list[tuple[str, str]] = []
    for part in raw.split(";"):
        if "=" not in part:
            continue
        name, value = part.split("=", 1)
        if name.strip():
            pairs.append((name.strip(), value.strip()))
    return pairs
