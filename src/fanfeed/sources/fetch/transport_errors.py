"""Sort an exception from the HTTP library into "timeout", "unreachable" or "not ours".

curl_cffi is loaded lazily and is never imported here, so the sort works on names, the module
the exception comes from, and the curl error code. How curl_cffi 0.17.0 names and raises its
errors was NOT verified in the official docs (docs/BUILD_LOG.md, build 13); the real-library tests
show it on the owner's machine. An exception that fits neither answer is NOT swallowed.
"""

from typing import Literal

# libcurl error code CURLE_OPERATION_TIMEDOUT.
CURL_TIMEOUT_CODE = 28

Kind = Literal["timeout", "unreachable"]


def classify_transport_error(exc: BaseException) -> Kind | None:
    """ "timeout", "unreachable" (connect, DNS, TLS, connection lost), or None (not a transport
    problem: a bug or something this client does not know, which must propagate)."""
    if isinstance(exc, TimeoutError):
        return "timeout"
    names = [cls.__name__.lower() for cls in type(exc).__mro__]
    if any("timeout" in name or "timedout" in name for name in names):
        return "timeout"
    if getattr(exc, "code", None) == CURL_TIMEOUT_CODE:
        return "timeout"
    if type(exc).__module__.split(".")[0] == "curl_cffi":
        return "unreachable"
    if isinstance(exc, OSError):  # ConnectionError, socket.gaierror and similar
        return "unreachable"
    return None
