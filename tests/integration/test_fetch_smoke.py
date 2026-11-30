"""Opt-in smoke test: one real request through `CurlFetcher`.

It runs ONLY when the environment variable FANFEED_SMOKE_REQUEST_FILE points to a request file
made by the sample tools (`make-request`, format "fanfeed-request-file", version 1: see
docs/BUILD_LOG.md, build 10). The file's `url` and `headers` are read; nothing is printed or
stored. No real URL is in the repository: the file stays on the owner's PC (samples_inbox/).
"""

import asyncio
import json
import os
from pathlib import Path
from typing import Any

import pytest

from fanfeed.domain import Source
from fanfeed.sources.fetch import CurlFetcher, FetchConfig, FetchRequest

VARIABLE = "FANFEED_SMOKE_REQUEST_FILE"

pytestmark = pytest.mark.skipif(
    not os.environ.get(VARIABLE),
    reason=(
        f"{VARIABLE} is not set. This smoke test makes one real request and only runs when it "
        "points to a request file made by the sample tools (for example "
        "samples_inbox\\rubiscore_onair.request.json)."
    ),
)


def _load_request_file() -> dict[str, Any]:
    path = Path(os.environ[VARIABLE])
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        pytest.fail(f"{VARIABLE}: cannot read {path.name} as JSON ({type(exc).__name__})")
    if not isinstance(data, dict):
        pytest.fail(f"{VARIABLE}: {path.name} must hold a JSON object")
    if data.get("format") != "fanfeed-request-file" or data.get("version") != 1:
        pytest.fail(f"{VARIABLE}: {path.name} is not a version 1 request file")
    if str(data.get("method", "GET")).upper() != "GET":
        pytest.fail(f"{VARIABLE}: only GET request files are supported")
    return data


def test_smoke_one_real_request_through_the_fetch_client_returns_2xx() -> None:
    data = _load_request_file()
    source = Source(str(data["source"]))
    headers = {str(name): str(value) for name, value in dict(data.get("headers", {})).items()}
    impersonate = data.get("impersonate")
    config = FetchConfig(impersonate=str(impersonate) if impersonate else None)
    request = FetchRequest(source, str(data["url"]), headers)

    async def scenario() -> int:
        async with CurlFetcher(source, config) as fetcher:
            response = await fetcher.fetch(request)
        return response.status

    status = asyncio.run(scenario(), loop_factory=asyncio.SelectorEventLoop)
    assert 200 <= status <= 299
