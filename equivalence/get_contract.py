from __future__ import annotations


from copy import deepcopy


import re


from pathlib import Path


from typing import Any


def map_get_fixture_paths(value: Any, fixture_base: str | Path, *, fixture_home: str | None = None) -> Any:
    """Map the owned base; its HOME spelling requires an explicit recorded home."""
    base = str(fixture_base).rstrip("/")
    if not base or not Path(base).is_absolute():
        raise ValueError("A private absolute fixture base is required")
    if fixture_home is not None and (not isinstance(fixture_home, str)
                                    or (fixture_home and not Path(fixture_home).is_absolute())):
        raise ValueError("A recorded absolute fixture home is required")
    if isinstance(value, str):
        aliases = [(base, True)]
        if fixture_home is not None:
            prefix = fixture_home if fixture_home.endswith("/") else fixture_home + "/"
            if base == fixture_home or base + "/" == prefix:
                aliases.append(("~", base == fixture_home))
            elif base.startswith(prefix):
                aliases.append(("~/" + base[len(prefix):], True))
            for alias, exact in list(aliases):
                escaped = re.sub(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]",
                                 lambda match: f"\\u{ord(match[0]):04x}", alias)
                if escaped != alias:
                    aliases.append((escaped, exact))
        for alias, exact in sorted(aliases, key=lambda item: len(item[0]), reverse=True):
            if exact and value == alias:
                return "$FIXTURE"
            value = value.replace(alias + "/", "$FIXTURE/")
        return value
    if isinstance(value, list):
        return [map_get_fixture_paths(item, base, fixture_home=fixture_home) for item in value]
    if isinstance(value, dict):
        return {key: map_get_fixture_paths(item, base, fixture_home=fixture_home) for key, item in value.items()}
    return deepcopy(value)
