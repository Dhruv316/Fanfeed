"""`inspect` and the HAR reader. Inputs are the MADE UP HAR and small made-up HARs."""

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from fanfeed.tools.samples.cli import main
from fanfeed.tools.samples.har import HarError, load_har, parse_har_time
from fanfeed.tools.samples.listing import shorten_url

HarFactory = Callable[[list[dict[str, Any]]], Path]
EntryFactory = Callable[..., dict[str, Any]]
ROW = re.compile(r"^\s*(\d+)\s+\d{4}-\d{2}-\d{2} ")


def run_inspect(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str]:
    code = main(["inspect", *args])
    return code, capsys.readouterr().out


def numbers(output: str) -> list[int]:
    return [int(m.group(1)) for line in output.splitlines() if (m := ROW.match(line))]


def test_default_hides_images_and_scripts_and_keeps_stable_numbers(
    handmade_har: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = run_inspect(capsys, str(handmade_har))
    assert code == 0
    assert numbers(out) == [1, 2, 3, 6, 7, 8, 9, 10, 11]
    assert "logo.png" not in out
    assert "app.js" not in out
    assert "2 entries hidden" in out


def test_all_shows_everything(handmade_har: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run_inspect(capsys, str(handmade_har), "--all")
    assert code == 0
    assert numbers(out) == list(range(1, 12))
    assert "logo.png" in out
    assert "app.js" in out


def test_contains_matches_body_or_url_case_insensitively_and_keeps_numbers(
    handmade_har: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _code, out = run_inspect(capsys, str(handmade_har), "--contains", "ALBATROSS")
    assert numbers(out) == [1, 2]
    _code, out = run_inspect(capsys, str(handmade_har), "--contains", "/V1/LIVE")
    assert numbers(out) == [8, 9]


def test_contains_finds_text_inside_a_base64_body_and_websocket_messages(
    handmade_har: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _code, out = run_inspect(capsys, str(handmade_har), "--contains", "code demo")
    assert numbers(out) == [3]
    _code, out = run_inspect(capsys, str(handmade_har), "--contains", "made-up goal")
    assert numbers(out) == [10]
    assert " ws " in out


def test_contains_with_no_match_says_so(
    handmade_har: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = run_inspect(capsys, str(handmade_har), "--contains", "no such words")
    assert code == 0
    assert "(nothing matches)" in out


def test_times_are_shown_in_utc(handmade_har: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _code, out = run_inspect(capsys, str(handmade_har))
    # Entry 9 is written as 21:01:00.000+05:30 in the HAR.
    row = next(line for line in out.splitlines() if line.strip().startswith("9 "))
    assert "2026-11-28 15:31:00.000" in row
    # Entries 8 and 9 differ only in time.
    row8 = next(line for line in out.splitlines() if line.strip().startswith("8 "))
    assert "2026-11-28 15:30:00.000" in row8


def test_parse_har_time_handles_offsets_fractions_and_refuses_guesses() -> None:
    moment = parse_har_time("2026-11-28T21:01:00.123+05:30")
    assert moment is not None
    assert moment.isoformat() == "2026-11-28T15:31:00.123000+00:00"
    long_fraction = parse_har_time("2026-11-28T15:30:00.1234567Z")
    assert long_fraction is not None
    assert long_fraction.microsecond == 123456
    assert parse_har_time("2026-11-28T15:30:00") is None  # no offset: not guessed
    assert parse_har_time("not a time") is None
    assert parse_har_time(None) is None


def test_never_prints_cookies_or_authorization_values(
    handmade_har: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _code, out = run_inspect(capsys, str(handmade_har), "--all")
    for secret in ("FAKEFAKE", "session=", "Bearer", "FAKETOKEN"):
        assert secret not in out


def test_secret_looking_query_values_are_masked_in_the_listing(
    write_har: HarFactory, make_entry: EntryFactory, capsys: pytest.CaptureFixture[str]
) -> None:
    entry = make_entry(url="https://api.example.invalid/v1/x?league=1&token=SECRETSECRET99")
    path = write_har([entry])
    _code, out = run_inspect(capsys, str(path), "--width", "200")
    assert "SECRETSECRET99" not in out
    assert "withheld" in out


def test_out_writes_the_same_listing_as_utf8(
    handmade_har: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "listing.txt"
    _code, out = run_inspect(capsys, str(handmade_har), "--out", str(target))
    written = target.read_text(encoding="utf-8")
    assert written.splitlines() == [line for line in out.splitlines() if "also written" not in line]


def test_a_har_without_bodies_explains_how_to_export(
    write_har: HarFactory, make_entry: EntryFactory, capsys: pytest.CaptureFixture[str]
) -> None:
    entry = make_entry(text=None)
    entry["response"]["content"]["size"] = 500
    path = write_har([entry])
    code, out = run_inspect(capsys, str(path))
    assert code == 1
    assert "no response bodies" in out
    assert "Export HAR" in out
    assert "Copy response" in out


def test_not_a_har_and_missing_file_give_clear_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bad = tmp_path / "bad.har"
    bad.write_text("this is not json", encoding="utf-8")
    code, out = run_inspect(capsys, str(bad))
    assert code == 1
    assert "not a HAR" in out
    wrong = tmp_path / "wrong.har"
    wrong.write_text(json.dumps({"hello": 1}), encoding="utf-8")
    code, out = run_inspect(capsys, str(wrong))
    assert code == 1
    assert "no log.entries" in out
    code, out = run_inspect(capsys, str(tmp_path / "missing.har"))
    assert code == 1
    assert "file not found" in out


def test_load_har_rejects_non_har_with_har_error(tmp_path: Path) -> None:
    path = tmp_path / "x.har"
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(HarError):
        load_har(path)


@pytest.mark.parametrize("width", [30, 50, 70])
def test_long_urls_are_shortened_but_keep_host_and_path_end(width: int) -> None:
    url = "https://api.example.invalid/very/long/path/with/many/parts/matches_today?league=demo"
    short = shorten_url(url, width)
    assert len(short) <= width
    assert short.startswith("api.example.invalid/...")
    tail = short.split("/...", 1)[1]
    assert len(tail) >= 5
    assert url.endswith(tail)


def test_short_urls_are_left_alone() -> None:
    assert shorten_url("https://a.example.invalid/x", 70) == "a.example.invalid/x"
