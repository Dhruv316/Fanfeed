"""A `Fetcher` that serves saved sample files instead of calling a source (A06b-2a).

It is a TEST DOUBLE: parser and adapter tests run offline against the real saved samples, and the
contract test kit (A06b-2b) and the later adapters use it in place of the real `CurlFetcher`.
It is never wired into the live service.

WHAT IT SERVES
The fetcher belongs to ONE source and reads `<fixtures>/<source>/`. A `ReplaySelection` says which
files it serves:
- `file_name`: exactly that file;
- `what` and `state` (either may be None for "any"): the LATEST matching sample (the one with the
  newest time in its name), served again on every call;
- the same with `all_in_order=True`: ALL matching samples, one per call, oldest first, like a
  live match seen minute by minute. When they run out the next call raises
  `ReplayExhaustedError` (default) or keeps serving the last one (`on_exhausted="repeat_last"`).
A request is matched to a selection by its exact URL (`routes`), falling back to the default
selection. The fetcher never guesses a URL: the test says which URL gets which sample.
A request that matches no route and has no default is a `ReplayError` (a setup mistake), unless
the fetcher was built with `unrouted="empty_result"` (A14d step 3, for the dev sample switch):
then it raises the typed `SourceEmptyResultError`, as a source that has nothing for that request.

WHAT THE RESPONSE LOOKS LIKE
`RawResponse(source, url=<the request URL>, status=200, headers={"content-type": <from the file
extension>}, body=<the file's bytes, unchanged>, fetched_at=<the time in the file name, UTC>,
elapsed_ms=0, redirects=0)`. The status is NOT stored in a sample file name, so 200 is an
assumption. The content type is also derived (json, html and txt give `application/json`,
`text/html` and `text/plain`, with no charset because none is known).

FILES ARE ONLY READ
Files are opened for reading only, their bytes are returned as they are, and nothing is ever
written, renamed or deleted. Selections are resolved when the fetcher is built (so a wrong name
fails early); file contents are read when a fetch happens, one file at a time (light on memory).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

from fanfeed.domain.enums import Source
from fanfeed.domain.errors import FanFeedError, SourceEmptyResultError
from fanfeed.sources.fetch.models import FetchRequest, RawResponse
from fanfeed.sources.sample_listing import SampleFile, list_samples, parse_sample_name

OnExhausted = Literal["error", "repeat_last"]
OnUnrouted = Literal["error", "empty_result"]
_DEFAULT_KEY: Final = None  # the key of the default selection in the cursors


class ReplayError(FanFeedError):
    """A problem with the replay itself (a wrong setup or a closed fetcher).

    It is deliberately NOT a `SourceError`: the source did nothing wrong, the test setup did, so
    the fetch layers treat it as a bug and show it instead of counting it as a source failure.
    """


class ReplaySampleNotFoundError(ReplayError):
    """The selection matches no sample file (or the named file is not a sample)."""


class ReplayExhaustedError(ReplayError):
    """An `all_in_order` selection has served all of its samples."""


@dataclass(frozen=True, slots=True)
class ReplaySelection:
    """Which sample files to serve. See the module text. `what` and `state` None means any."""

    file_name: str | None = None
    what: str | None = None
    state: str | None = None
    all_in_order: bool = False

    def __post_init__(self) -> None:
        if self.file_name is None:
            return
        if self.what is not None or self.state is not None or self.all_in_order:
            raise ValueError("a file name cannot be combined with what, state or all_in_order")
        name = self.file_name
        if not name or "\\" in name or Path(name).name != name:
            raise ValueError("file_name must be a plain file name, not a path")


def _read_sample(path: Path) -> bytes:
    """The bytes of one sample, opened for reading only."""
    try:
        with path.open("rb") as handle:
            return handle.read()
    except OSError as exc:
        problem = f"could not read the sample file {path.name}: {type(exc).__name__}"
        raise ReplayError(problem) from exc


def _resolve(
    fixtures_dir: Path, source: Source, selection: ReplaySelection
) -> tuple[SampleFile, ...]:
    """The files `selection` stands for, oldest first. Raises if there is none."""
    if selection.file_name is not None:
        parsed = parse_sample_name(selection.file_name)
        path = fixtures_dir / source.value / selection.file_name
        if parsed is None:
            raise ReplaySampleNotFoundError(
                f"{selection.file_name} does not follow the sample naming rule "
                "(a replayed sample needs the time in its name), or is an ignored file"
            )
        if not path.is_file():
            raise ReplaySampleNotFoundError(
                f"no sample file {selection.file_name} in the folder of {source.value}"
            )
        return (
            SampleFile(
                source=source,
                path=path,
                what=parsed.what,
                state=parsed.state,
                taken_at=parsed.taken_at,
                sequence=parsed.sequence,
                extension=parsed.extension,
            ),
        )
    samples = list_samples(fixtures_dir, source, what=selection.what, state=selection.state)
    if not samples:
        raise ReplaySampleNotFoundError(
            f"no {source.value} sample matches what={selection.what!r}, state={selection.state!r}"
        )
    return samples if selection.all_in_order else samples[-1:]


class ReplayFetcher:
    """Serves saved samples as `RawResponse` objects. Implements `Fetcher`."""

    def __init__(
        self,
        fixtures_dir: Path,
        source: Source,
        selection: ReplaySelection | None = None,
        *,
        routes: Mapping[str, ReplaySelection] | None = None,
        on_exhausted: OnExhausted = "error",
        unrouted: OnUnrouted = "error",
    ) -> None:
        if selection is None and not routes:
            raise ValueError("give a default selection, routes, or both")
        if on_exhausted not in ("error", "repeat_last"):
            raise ValueError('on_exhausted must be "error" or "repeat_last"')
        if unrouted not in ("error", "empty_result"):
            raise ValueError('unrouted must be "error" or "empty_result"')
        self._unrouted = unrouted
        self._source = source
        self._on_exhausted = on_exhausted
        self._plans: dict[str | None, tuple[ReplaySelection, tuple[SampleFile, ...]]] = {}
        if selection is not None:
            self._plans[_DEFAULT_KEY] = (selection, _resolve(fixtures_dir, source, selection))
        for url, chosen in (routes or {}).items():
            self._plans[url] = (chosen, _resolve(fixtures_dir, source, chosen))
        self._cursors: dict[str | None, int] = {}
        self._requests: list[FetchRequest] = []
        self._served: list[str] = []
        self._closed = False

    @property
    def source(self) -> Source:
        return self._source

    @property
    def requests(self) -> tuple[FetchRequest, ...]:
        """Every request received, in order."""
        return tuple(self._requests)

    @property
    def served_files(self) -> tuple[str, ...]:
        """The file names served, in order."""
        return tuple(self._served)

    async def fetch(self, request: FetchRequest) -> RawResponse:
        if self._closed:
            raise ReplayError("the replay fetcher is closed")
        if request.source is not self._source:
            wrong = f"this replay fetcher serves {self._source.value}, not {request.source.value}"
            raise ValueError(wrong)
        key: str | None = request.url if request.url in self._plans else _DEFAULT_KEY
        plan = self._plans.get(key)
        if plan is None:
            if self._unrouted == "empty_result":
                raise SourceEmptyResultError(
                    self._source, "no saved sample belongs to this request (replay)"
                )
            raise ReplayError("no route matches this request URL and there is no default")
        selection, samples = plan
        # Nothing is awaited between choosing the sample and moving the cursor, so two
        # concurrent fetches can never be given the same sample of an `all_in_order` selection.
        index = self._choose(key, selection, samples)
        sample = samples[index]
        body = _read_sample(sample.path)
        if selection.all_in_order:
            self._cursors[key] = index + 1
        self._requests.append(request)
        self._served.append(sample.name)
        return RawResponse(
            source=self._source,
            url=request.url,
            status=200,
            headers={"content-type": sample.content_type},
            body=body,
            fetched_at=sample.taken_at,
            elapsed_ms=0,
            redirects=0,
        )

    def _choose(
        self, key: str | None, selection: ReplaySelection, samples: tuple[SampleFile, ...]
    ) -> int:
        if not selection.all_in_order:
            return len(samples) - 1
        index = self._cursors.get(key, 0)
        if index < len(samples):
            return index
        if self._on_exhausted == "repeat_last":
            return len(samples) - 1
        raise ReplayExhaustedError(f"all {len(samples)} samples of the selection were served")

    async def aclose(self) -> None:
        """Nothing to release; afterwards `fetch` raises `ReplayError`. Safe to call twice."""
        self._closed = True
