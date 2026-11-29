"""`make-request` and `check`. All inputs are MADE UP; tests use temporary folders only."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from fanfeed.tools.samples.check_cmd import build_reports
from fanfeed.tools.samples.cli import main
from fanfeed.tools.samples.notes import NOTES_NAME

HarFactory = Callable[[list[dict[str, Any]]], Path]
EntryFactory = Callable[..., dict[str, Any]]
VALID = '{"made": "up"}'


def run_request(capsys: pytest.CaptureFixture[str], har: Path, out: Path, *args: str) -> int:
    argv = ["make-request", str(har), "--out", str(out), *args]
    code = main(argv)
    capsys.readouterr()
    return code


def put(folder: Path, source: str, name: str, content: str = VALID) -> Path:
    directory = folder / source
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_bytes(content.encode("utf-8"))
    return path


def run_check(capsys: pytest.CaptureFixture[str], folder: Path) -> tuple[int, str]:
    code = main(["check", "--fixtures-dir", str(folder)])
    return code, capsys.readouterr().out


# ---------------------------------------------------------------- make-request


def test_request_file_has_the_documented_fields_and_defaults(
    handmade_har: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "request.json"
    code = run_request(
        capsys, handmade_har, target, "--pick=1", "--source=flashscore", "--what=live_list"
    )
    assert code == 0
    document = json.loads(target.read_text(encoding="utf-8"))
    assert document["format"] == "fanfeed-request-file"
    assert document["version"] == 1
    assert document["source"] == "flashscore"
    assert document["what"] == "live_list"
    assert document["url"] == "https://api.example.invalid/v1/matches?league=demo"
    assert document["method"] == "GET"
    assert document["interval_seconds"] == 60
    assert document["duration_minutes"] == 120
    assert document["har_entry"] == 1


def test_request_file_drops_secrets_pseudo_and_browser_managed_headers_with_reasons(
    handmade_har: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "request.json"
    run_request(capsys, handmade_har, target, "--pick=1", "--source=flashscore", "--what=fixtures")
    document = json.loads(target.read_text(encoding="utf-8"))
    assert document["headers"] == {"accept": "application/json", "x-demo-sign": "MADEUP-SIGN-1"}
    dropped = {item["name"]: item["reason"] for item in document["dropped_headers"]}
    assert set(dropped) == {
        ":authority",
        ":method",
        "user-agent",
        "sec-fetch-mode",
        "accept-encoding",
        "host",
    }
    assert all(reason for reason in dropped.values())


def test_request_file_never_holds_cookie_or_authorization_values(
    handmade_har: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "request.json"
    run_request(capsys, handmade_har, target, "--pick=7", "--source=scores365", "--what=fixtures")
    text = target.read_text(encoding="utf-8")
    assert "FAKEFAKE" not in text
    assert "session=" not in text
    assert "Bearer" not in text
    assert "x-demo-token" in text  # kept in the local file, with a warning on the console


def test_request_file_warns_about_secret_looking_header_names(
    handmade_har: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(
        [
            "make-request",
            str(handmade_har),
            "--pick=7",
            "--source=flashscore",
            "--what=fixtures",
            "--out",
            str(tmp_path / "r.json"),
        ]
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "WARNING" in out
    assert "x-demo-token" in out
    assert "FAKETOKENVALUE123" not in out


def test_request_with_a_body_or_not_get_is_refused_and_nothing_is_written(
    handmade_har: Path,
    write_har: HarFactory,
    make_entry: EntryFactory,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    target = tmp_path / "request.json"
    args = ("--source=flashscore", "--what=fixtures")
    assert run_request(capsys, handmade_har, target, "--pick=11", *args) == 1
    get_with_body = write_har([make_entry(post_text='{"q": 1}')])
    main(["make-request", str(get_with_body), "--pick=1", *args, "--out", str(target)])
    assert "request body" in capsys.readouterr().out
    assert run_request(capsys, get_with_body, target, "--pick=1", *args) == 1
    assert not target.exists()


def test_request_unknown_entry_and_bad_numbers_are_refused(
    handmade_har: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "request.json"
    args = ("--source=flashscore", "--what=fixtures")
    assert run_request(capsys, handmade_har, target, "--pick=99", *args) == 1
    assert run_request(capsys, handmade_har, target, "--pick=1", "--interval-seconds=0", *args) == 1
    assert not target.exists()


def test_request_what_must_come_from_the_vocabulary(handmade_har: Path, tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as stopped:
        main(
            [
                "make-request",
                str(handmade_har),
                "--pick=1",
                "--source=flashscore",
                "--what=unlabeled",
                "--out",
                str(tmp_path / "r.json"),
            ]
        )
    assert stopped.value.code == 2


def test_request_file_format_is_documented_in_the_module() -> None:
    from fanfeed.tools.samples import request_cmd

    doc = request_cmd.__doc__ or ""
    for word in ("version", "interval_seconds", "duration_minutes", "headers", "url", "method"):
        assert word in doc


# ----------------------------------------------------------------------- check


def test_empty_fixtures_is_a_report_with_exit_code_zero(
    fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for source in ("flashscore", "rubiscore", "scores365"):
        (fixtures_dir / source).mkdir()
        (fixtures_dir / source / ".gitkeep").write_bytes(b"")
    code, out = run_check(capsys, fixtures_dir)
    assert code == 0
    assert out.count("real samples: 0") == 3
    assert "missing" in out
    assert "1. Fixtures list" in out
    assert "No rule violations" in out


def test_coverage_counts_labels_and_polled_samples_are_listed_apart(
    fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    put(fixtures_dir, "flashscore", "fixtures_na_20261128-153000.json")
    put(fixtures_dir, "flashscore", "match_detail_live_20261128-153100.json")
    put(fixtures_dir, "flashscore", "lineups_lineup_unpublished_20261128-153200.json")
    put(fixtures_dir, "flashscore", "live_list_poll_20261128-153300.json")
    put(fixtures_dir, "flashscore", "live_list_poll_20261128-153400.json")
    flash = {r.source: r for r in build_reports(fixtures_dir)}["flashscore"]
    assert len(flash.real) == 3
    assert len(flash.polled) == 2
    present = {item.key: count for item, count in flash.coverage}
    assert present["fixtures"] == 1
    assert present["detail_live"] == 1
    assert present["state_live"] == 1  # a live match detail covers "a match: live"
    assert present["lineup_unpublished"] == 1
    assert present["live_list"] == 0  # polled samples do not count against the checklist
    code, out = run_check(capsys, fixtures_dir)
    assert code == 0
    assert "polled samples: 2" in out
    assert "live_list_poll_20261128-153300.json" in out


def test_rubiscore_has_ratings_items_and_the_others_do_not(fixtures_dir: Path) -> None:
    reports = {r.source: r for r in build_reports(fixtures_dir)}
    keys = {name: {item.key for item, _ in r.coverage} for name, r in reports.items()}
    assert "ratings_live" in keys["rubiscore"]
    assert "ratings_live" not in keys["flashscore"]
    assert "lineup_live" in keys["flashscore"]
    assert "lineup_live" not in keys["rubiscore"]


def test_files_that_break_the_naming_rule_are_violations(
    fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    put(fixtures_dir, "flashscore", "match_live.json")
    put(fixtures_dir, "flashscore", "fixtures_na_20261328-153000.json")  # month 13
    put(fixtures_dir, "flashscore", "stuff_na_20261128-153000.json")  # label not in vocabulary
    put(fixtures_dir, "flashscore", "fixtures_na_20261128-153000.csv")
    code, out = run_check(capsys, fixtures_dir)
    assert code == 1
    for name in ("match_live.json", "fixtures_na_20261328-153000.json", "stuff_na_2026"):
        assert name in out
    assert "RULE VIOLATIONS: 4" in out


def test_invalid_json_is_a_violation_and_valid_json_is_not(
    fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    put(fixtures_dir, "scores365", "fixtures_na_20261128-153000.json", "{not json")
    put(fixtures_dir, "scores365", "live_list_na_20261128-153000.json")
    put(fixtures_dir, "scores365", "match_detail_live_20261128-153000.txt", "{not json but txt")
    code, out = run_check(capsys, fixtures_dir)
    assert code == 1
    assert "RULE VIOLATIONS: 1" in out
    assert "fixtures_na_20261128-153000.json" in out


def test_secret_like_text_in_notes_is_reported_by_line_and_kind_never_printed(
    fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    notes = "\n".join(
        [
            "# Notes",
            "Authorization: Bearer FAKEFAKEFAKEFAKE",
            "cookie: sessionid=FAKEFAKEFAKE",
            "api_key = FAKEFAKEFAKE1234",
            "eyJFAKEFAKE1234.eyJFAKEFAKE5678.FAKEFAKESIGN1234",
            "Request headers removed (2): cookie, authorization",
            "A line about cookies and tokens without values.",
        ]
    )
    put(fixtures_dir, "rubiscore", NOTES_NAME, notes)
    code, out = run_check(capsys, fixtures_dir)
    assert code == 1
    assert "RULE VIOLATIONS: 4" in out
    assert "line 2" in out
    assert "line 5" in out
    assert "line 6" not in out
    assert "FAKEFAKE" not in out
    assert "eyJ" not in out


def test_samples_without_a_notes_entry_unlabeled_and_todo_are_reported_not_failed(
    handmade_har: Path, fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    save_args = ["--fixtures-dir", str(fixtures_dir), "--source=flashscore", "--pick=1"]
    main(["save", str(handmade_har), *save_args])
    put(fixtures_dir, "flashscore", "fixtures_na_20261128-160000.json")  # no notes entry
    capsys.readouterr()
    code, out = run_check(capsys, fixtures_dir)
    assert code == 0
    assert "unlabeled_unlabeled_20261128-153000.json" in out
    # Listed twice: as unlabeled and as TODO in the notes.
    assert out.count("unlabeled_unlabeled_20261128-153000.json") == 2
    assert "samples without a notes entry" in out
    assert "fixtures_na_20261128-160000.json" in out


def test_handmade_underscore_dot_files_and_tool_tests_never_count(
    fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    put(fixtures_dir, "flashscore", "HANDMADE_fixtures_na_20261128-153000.json", "{bad json")
    put(fixtures_dir, "flashscore", "_scratch.json", "{bad json")
    put(fixtures_dir, "flashscore", ".gitkeep", "")
    put(fixtures_dir, "tool_tests", "fixtures_na_20261128-153000.json")
    code, out = run_check(capsys, fixtures_dir)
    assert code == 0
    assert "real samples: 0" in out
    assert "tool_tests" not in out
    assert "ignored files: 3" in out


def test_check_on_a_missing_fixtures_folder_explains_itself(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = run_check(capsys, tmp_path / "nowhere")
    assert code == 1
    assert "fixtures folder not found" in out
