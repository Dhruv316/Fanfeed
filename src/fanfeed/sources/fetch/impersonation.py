"""Choose the curl_cffi browser impersonation target. The choice is a pure function.

No target name is written in the code. At run time the list comes from the installed curl_cffi.
"""

import importlib
import re
from collections.abc import Collection

_CHROME_VERSION = re.compile(r"^chrome(\d+)$")


class ImpersonationError(ValueError):
    """No usable impersonation target. The message says what to do."""


def pick_impersonation_target(names: Collection[str], explicit: str | None = None) -> str:
    """The explicit name (it must be in `names`), else the newest `chrome<number>` in `names`.

    Android and other variants (for example a trailing letter) are not considered "newest Chrome".
    """
    if explicit is not None:
        if explicit in names:
            return explicit
        close = sorted(name for name in names if name.startswith(explicit[:4]))[:8]
        hint = f" Some names with the same start: {', '.join(close)}." if close else ""
        raise ImpersonationError(
            f"the impersonation target {explicit!r} is not supported by the installed curl_cffi."
            f"{hint} Fix FANFEED_FETCH_IMPERSONATE or leave it empty."
        )
    best: tuple[int, str] | None = None
    for name in names:
        match = _CHROME_VERSION.match(name)
        if match is not None and (best is None or int(match.group(1)) > best[0]):
            best = (int(match.group(1)), name)
    if best is None:
        raise ImpersonationError(
            "no chrome impersonation target found in the installed curl_cffi's list. Set "
            "FANFEED_FETCH_IMPERSONATE to a target name from the curl_cffi documentation."
        )
    return best[1]


def installed_impersonation_names() -> frozenset[str]:
    """The target names the installed curl_cffi lists (its `BrowserType` enum).

    Raises `ImpersonationError` when curl_cffi is missing or cannot list its targets. That the
    enum exists in the locked version was seen working on the owner's machine (A05a fix 1).
    """
    try:
        module = importlib.import_module("curl_cffi.requests")
        browser_type = module.BrowserType
        names = {str(member.value) for member in browser_type}
    except Exception as exc:  # no library, no enum or a different shape: all mean "cannot list"
        raise ImpersonationError(
            "cannot list the impersonation targets: curl_cffi is not installed or does not "
            "list them. Run `uv sync --locked`, or set FANFEED_FETCH_IMPERSONATE."
        ) from exc
    if not names:
        raise ImpersonationError("the installed curl_cffi lists no impersonation targets")
    return frozenset(names)
