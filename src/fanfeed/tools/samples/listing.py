"""Text for `inspect`: rows, URL shortening and time format."""

from datetime import datetime

from fanfeed.tools.samples.har import HarEntry
from fanfeed.tools.samples.headers import mask_url

HEADER_ROW = (
    f"{'#':>4}  {'time (UTC)':<23}  {'method':<6}  {'stat':>4}  {'type':<10}  {'size':>8}  url"
)


def shorten_url(url: str, width: int) -> str:
    """Fit a URL on one line, keeping the host and the end of the path (ASCII only)."""
    bare = url.split("://", 1)[1] if "://" in url else url
    if len(bare) <= width:
        return bare
    host, slash, rest = bare.partition("/")
    if not slash:
        return bare[: max(width - 3, 1)] + "..."
    if len(host) > width - 8:
        host = host[: max(width - 11, 1)] + "..."
    room = width - len(host) - len("/...")
    if room < 1:
        return host
    return f"{host}/...{rest[-room:]}"


def format_time(moment: datetime | None) -> str:
    if moment is None:
        return "unknown time           "
    return moment.strftime("%Y-%m-%d %H:%M:%S.") + f"{moment.microsecond // 1000:03d}"


def format_row(entry: HarEntry, url_width: int) -> str:
    size = entry.body_size()
    size_text = "none" if size is None else str(size)
    status = str(entry.status) if entry.status else "-"
    url = shorten_url(mask_url(entry.url), url_width)
    return (
        f"{entry.index:>4}  {format_time(entry.started_utc)}  {entry.method:<6}  {status:>4}  "
        f"{entry.type_label:<10}  {size_text:>8}  {url}"
    )
