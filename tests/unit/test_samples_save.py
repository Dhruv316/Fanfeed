"""`save`: naming, exact bytes, no overwrite, size limit, notes. All inputs are MADE UP."""

import base64
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from fanfeed.tools.samples.cli import main
from fanfeed.tools.samples.constants import ALL_STATES, STATES, WHATS
from fanfeed.tools.samples.naming import path_too_long
from fanfeed.tools.samples.notes import sections

HarFactory = Callable[[list[dict[str, Any]]], Path]
EntryFactory = Callable[..., dict[str, Any]]


def run_save(
    capsys: pytest.CaptureFixture[str], har: Path, fixtures: Path, *args: str
) -> tuple[int, str]:
    argv = ["save", str(har), "--fixtures-dir", str(fixtures), *args]
    code = main(argv)
    return code, capsys.readouterr().out


def names(fixtures: Path, source: str = "flashscore") -> list[str]:
    return sorted(p.name for p in (fixtures / source).iterdir() if p.name != "_notes.md")


def test_named_by_what_state_and_the_har_entry_time_in_utc(
    handmade_har: Path, fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _out = run_save(
        capsys,
        handmade_har,
        fixtures_dir,
        "--source=flashscore",
        "--pick=1",
        "--what=fixtures",
        "--state=na",
    )
    assert code == 0
    assert names(fixtures_dir) == ["fixtures_na_20261128-153000.json"]


def test_time_zone_offsets_become_utc_and_entries_differing_only_in_time_get_two_names(
    handmade_har: Path, fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_save(
        capsys,
        handmade_har,
        fixtures_dir,
        "--source=flashscore",
        "--pick=8,9",
        "--what=live_list",
        "--state=na",
    )
    assert names(fixtures_dir) == [
        "live_list_na_20261128-153000.json",
        "live_list_na_20261128-153100.json",  # entry 9 is 21:01 at +05:30
    ]


def test_bytes_are_written_exactly_crlf_and_non_ascii_included(
    handmade_har: Path, fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_save(
        capsys, handmade_har, fixtures_dir, "--source=rubiscore", "--pick=1,2,3", "--what=ratings"
    )
    folder = fixtures_dir / "rubiscore"
    html = (folder / "ratings_unlabeled_20261128-153000.html").read_bytes()
    expected = "<html>\r\n<body>Madeira Rovers v Zürich Albatross\r\n</body>\r\n</html>\r\n"
    assert html == expected.encode()
    assert b"\r\n" in html
    assert b"\n" not in html.replace(b"\r\n", b"")
    document = (folder / "ratings_unlabeled_20261128-153000.json").read_bytes()
    assert document == '{"matches":[{"home":"Madeira Rovers","away":"Zürich Albatross"}]}'.encode()
    assert b"Z\xc3\xbcrich" in document
    text = (folder / "ratings_unlabeled_20261128-153000.txt").read_bytes()
    assert text == base64.b64decode(base64.b64encode("Ünïcode demo\r\n¬feed".encode()))


def test_base64_body_is_decoded_to_the_original_bytes(
    handmade_har: Path, fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_save(capsys, handmade_har, fixtures_dir, "--source=flashscore", "--pick=3")
    (path,) = list((fixtures_dir / "flashscore").glob("*.txt"))
    assert path.read_bytes() == "Ünïcode demo\r\n¬feed".encode()


def test_never_overwrites_and_a_second_identical_run_changes_nothing(
    handmade_har: Path, fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = ("--source=flashscore", "--all-data", "--what=match_detail", "--state=live")
    code, first = run_save(capsys, handmade_har, fixtures_dir, *args)
    assert code == 0
    before = {p.name: p.read_bytes() for p in (fixtures_dir / "flashscore").iterdir()}
    code, second = run_save(capsys, handmade_har, fixtures_dir, *args)
    after = {p.name: p.read_bytes() for p in (fixtures_dir / "flashscore").iterdir()}
    assert code == 0
    assert before == after
    assert "Saved 0, skipped 7, dropped 2" in second
    assert "Saved 7, skipped 0, dropped 2" in first


def test_an_existing_file_with_other_content_is_kept_and_the_new_body_gets_a_new_name(
    handmade_har: Path, fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = fixtures_dir / "flashscore"
    folder.mkdir()
    existing = folder / "fixtures_na_20261128-153000.json"
    existing.write_bytes(b"older content, must not change")
    run_save(
        capsys,
        handmade_har,
        fixtures_dir,
        "--source=flashscore",
        "--pick=1",
        "--what=fixtures",
        "--state=na",
    )
    assert existing.read_bytes() == b"older content, must not change"
    assert (folder / "fixtures_na_20261128-153000-2.json").exists()


def test_two_bodies_in_the_same_second_are_both_kept_and_repeat_runs_are_idempotent(
    write_har: HarFactory,
    make_entry: EntryFactory,
    fixtures_dir: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    har = write_har([make_entry(text='{"n": 1}'), make_entry(text='{"n": 2}')])
    args = ("--source=scores365", "--all-data", "--what=fixtures", "--state=na")
    run_save(capsys, har, fixtures_dir, *args)
    assert names(fixtures_dir, "scores365") == [
        "fixtures_na_20261128-153000-2.json",
        "fixtures_na_20261128-153000.json",
    ]
    _code, out = run_save(capsys, har, fixtures_dir, *args)
    assert "Saved 0, skipped 2" in out
    assert len(names(fixtures_dir, "scores365")) == 2


def test_bodies_over_the_limit_are_skipped_with_a_message(
    handmade_har: Path, fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = ("--source=flashscore", "--pick=1", "--max-size-mb=0.00001")
    code, out = run_save(capsys, handmade_har, fixtures_dir, *args)
    assert code == 1
    assert "over the limit" in out
    assert names(fixtures_dir) == []


def test_unlabeled_when_labels_are_not_given_and_the_notes_mark_todo(
    handmade_har: Path, fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_save(capsys, handmade_har, fixtures_dir, "--source=flashscore", "--pick=1")
    assert names(fixtures_dir) == ["unlabeled_unlabeled_20261128-153000.json"]
    notes = (fixtures_dir / "flashscore" / "_notes.md").read_text(encoding="utf-8")
    entry = sections(notes)["unlabeled_unlabeled_20261128-153000.json"]
    assert "TODO" in entry


def test_only_the_label_that_is_given_is_used(
    handmade_har: Path, fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_save(capsys, handmade_har, fixtures_dir, "--source=flashscore", "--pick=1", "--state=live")
    assert names(fixtures_dir) == ["unlabeled_live_20261128-153000.json"]


def test_notes_skeleton_follows_docs_06_and_each_entry_has_the_required_fields(
    handmade_har: Path, fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_save(
        capsys,
        handmade_har,
        fixtures_dir,
        "--source=rubiscore",
        "--pick=1",
        "--what=ratings",
        "--state=live",
    )
    notes = (fixtures_dir / "rubiscore" / "_notes.md").read_text(encoding="utf-8")
    assert notes.startswith("# Sample notes: rubiscore")
    assert "Ratings during the match" in notes  # Rubiscore only item
    assert "Lineup not yet published" not in notes  # not a Rubiscore item
    assert "Terms and robots notes" in notes
    assert "DevTools" in notes and "Copy response" in notes
    entry = sections(notes)["ratings_live_20261128-153000.json"]
    for field in (
        "- URL: https://api.example.invalid/v1/matches?league=demo",
        "- Method: GET",
        "- Status: 200",
        "- Content type: application/json",
        "- Captured (UTC): 2026-11-28 15:30:00 UTC",
        "- What: ratings",
        "- Match state: live",
        "- Found via: HAR export",
        "- Headers that were needed",
        "- How it was found",
        "- Anything strange:",
        "- Terms and robots notes:",
    ):
        assert field in entry
    assert "TODO" not in entry


def test_notes_are_append_only_existing_text_is_never_edited(
    handmade_har: Path, fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = fixtures_dir / "flashscore"
    folder.mkdir()
    original = "# My own notes\r\nWritten by the owner, with odd endings\r\nno final newline"
    (folder / "_notes.md").write_bytes(original.encode())
    run_save(capsys, handmade_har, fixtures_dir, "--source=flashscore", "--pick=1,2")
    after = (folder / "_notes.md").read_bytes()
    assert after.startswith(original.encode())
    assert len(sections(after.decode())) == 2
    run_save(capsys, handmade_har, fixtures_dir, "--source=flashscore", "--pick=2,3")
    final = (folder / "_notes.md").read_bytes()
    assert final.startswith(after)
    assert len(sections(final.decode())) == 3


def test_headers_cookie_authorization_and_pseudo_headers_are_removed_and_counted(
    handmade_har: Path, fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_save(capsys, handmade_har, fixtures_dir, "--source=flashscore", "--pick=7")
    notes = (fixtures_dir / "flashscore" / "_notes.md").read_text(encoding="utf-8")
    entry = sections(notes)["unlabeled_unlabeled_20261128-153002.json"]
    assert "Request headers removed (3): :authority, cookie, authorization" in entry
    assert "Request headers kept (2):" in entry
    assert "  - accept: application/json" in entry
    for secret in ("FAKEFAKE", "session=", "Bearer"):
        assert secret not in notes
    # A kept header whose NAME looks like a secret has its value withheld.
    assert "x-demo-token: <withheld" in entry
    assert "FAKETOKENVALUE123" not in notes


def test_ordinary_headers_are_kept_with_their_values(
    handmade_har: Path, fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_save(capsys, handmade_har, fixtures_dir, "--source=flashscore", "--pick=1")
    notes = (fixtures_dir / "flashscore" / "_notes.md").read_text(encoding="utf-8")
    assert "  - x-demo-sign: MADEUP-SIGN-1" in notes
    assert "Request headers removed (2): :authority, :method" in notes


@pytest.mark.parametrize(
    ("pick", "reason"),
    [
        ("4", "not a text, JSON or HTML body"),
        ("6", "no body for this entry"),
        ("10", "WebSocket messages are not a response body"),
    ],
)
def test_entries_that_cannot_be_saved_are_dropped_with_a_reason(
    handmade_har: Path,
    fixtures_dir: Path,
    capsys: pytest.CaptureFixture[str],
    pick: str,
    reason: str,
) -> None:
    args = ("--source=flashscore", f"--pick={pick}")
    code, out = run_save(capsys, handmade_har, fixtures_dir, *args)
    assert code == 1
    assert reason in out
    assert names(fixtures_dir) == []


def test_a_hidden_script_is_text_so_a_deliberate_pick_of_it_is_saved(
    handmade_har: Path, fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _out = run_save(capsys, handmade_har, fixtures_dir, "--source=flashscore", "--pick=5")
    assert code == 0
    assert names(fixtures_dir) == ["unlabeled_unlabeled_20261128-153001.txt"]


def test_unknown_entry_number_stops_before_anything_is_written(
    handmade_har: Path, fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = run_save(capsys, handmade_har, fixtures_dir, "--source=flashscore", "--pick=1,99")
    assert code == 1
    assert "no entry numbered 99" in out
    assert not (fixtures_dir / "flashscore").exists()


def test_all_data_saves_every_data_entry_that_has_a_body(
    handmade_har: Path, fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = run_save(capsys, handmade_har, fixtures_dir, "--source=scores365", "--all-data")
    assert code == 0
    assert "Saved 7, skipped 0, dropped 2" in out
    assert len(names(fixtures_dir, "scores365")) == 7


def test_entry_without_a_usable_time_is_dropped_not_guessed(
    write_har: HarFactory,
    make_entry: EntryFactory,
    fixtures_dir: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    har = write_har([make_entry(start="2026-11-28T15:30:00")])
    code, out = run_save(capsys, har, fixtures_dir, "--source=flashscore", "--pick=1")
    assert code == 1
    assert "no start time" in out
    assert names(fixtures_dir) == []


def test_extension_follows_the_declared_content_type_not_the_body(
    write_har: HarFactory,
    make_entry: EntryFactory,
    fixtures_dir: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    har = write_har([make_entry(mime="text/plain", text='{"looks": "like json"}')])
    run_save(capsys, har, fixtures_dir, "--source=flashscore", "--pick=1")
    assert names(fixtures_dir) == ["unlabeled_unlabeled_20261128-153000.txt"]


def test_a_path_that_would_be_too_long_for_windows_is_refused(
    write_har: HarFactory,
    make_entry: EntryFactory,
    fixtures_dir: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # No long folder is created (Windows cannot make one): the length check is replaced.
    monkeypatch.setattr("fanfeed.tools.samples.save_cmd.path_too_long", lambda _path: True)
    har = write_har([make_entry()])
    code, out = run_save(capsys, har, fixtures_dir, "--source=flashscore", "--pick=1")
    assert code == 1
    assert "too long for Windows" in out
    assert names(fixtures_dir) == []


def test_path_too_long_measures_the_absolute_path(tmp_path: Path) -> None:
    assert not path_too_long(tmp_path / "short.json")
    assert path_too_long(tmp_path / ("d" * 120) / ("e" * 120) / "x.json")


def test_poll_is_reserved_and_the_vocabulary_has_one_home(
    handmade_har: Path, fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as stopped:
        main(["save", str(handmade_har), "--source=flashscore", "--pick=1", "--state=poll"])
    assert stopped.value.code == 2
    assert "poll" not in STATES
    assert "poll" in ALL_STATES
    capsys.readouterr()
    with pytest.raises(SystemExit):
        main(["save", "--help"])
    help_text = capsys.readouterr().out
    for word in (*WHATS, *STATES):
        assert word in help_text


def test_missing_fixtures_folder_gives_a_clear_error(
    handmade_har: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = run_save(capsys, handmade_har, tmp_path / "nope", "--source=flashscore", "--pick=1")
    assert code == 1
    assert "fixtures folder not found" in out


def test_notes_json_survives_a_round_trip_through_the_made_up_har(handmade_har: Path) -> None:
    # Guard: the made-up HAR stays valid JSON and says it is made up.
    document = json.loads(handmade_har.read_text(encoding="utf-8"))
    assert "MADE UP" in document["log"]["comment"]
    assert all(".invalid" in e["request"]["url"] for e in document["log"]["entries"]), (
        "only fake hosts are allowed in the made-up HAR"
    )
