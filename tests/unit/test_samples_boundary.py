"""The tools stay out of the live service; console and header helpers. Inputs are MADE UP."""

import ast
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

from fanfeed.tools.samples.cli import COMMANDS, build_parser
from fanfeed.tools.samples.console import make_console_safe, write_text_file
from fanfeed.tools.samples.headers import filter_headers, mask_url

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "fanfeed"


def test_no_service_module_imports_the_tools_statically() -> None:
    offenders: list[str] = []
    for path in SRC.rglob("*.py"):
        if "tools" in path.relative_to(SRC).parts[:1]:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
                if node.module == "fanfeed":
                    names += [f"fanfeed.{alias.name}" for alias in node.names]
            if any(name == "fanfeed.tools" or name.startswith("fanfeed.tools.") for name in names):
                offenders.append(str(path))
    assert offenders == []


def test_importing_the_service_does_not_import_the_tools() -> None:
    code = (
        "import sys, json\n"
        "import fanfeed.api.app, fanfeed.__main__\n"
        "print(json.dumps([m for m in sys.modules if m.startswith('fanfeed.tools')]))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT, check=True
    )
    assert json.loads(result.stdout.strip().splitlines()[-1]) == []


def test_commands_are_registered_in_one_place_and_poll_needs_a_request_file() -> None:
    # A05 asserted that `poll` did not exist yet. A05a adds it, so the list now ends with it.
    assert [command.name for command in COMMANDS] == [
        "inspect",
        "save",
        "make-request",
        "check",
        "poll",
    ]
    with pytest.raises(SystemExit) as stopped:
        build_parser().parse_args(["poll"])
    assert stopped.value.code == 2


def test_console_output_does_not_crash_on_characters_the_console_cannot_encode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raw = io.BytesIO()
    narrow = io.TextIOWrapper(raw, encoding="ascii", write_through=True)
    monkeypatch.setattr(sys, "stdout", narrow)
    with pytest.raises(UnicodeEncodeError):
        print("Zürich")
    make_console_safe()
    print("Zürich Ünï")
    narrow.flush()
    assert raw.getvalue().startswith(b"Z?rich")


def test_text_files_are_written_as_utf8_with_lf(tmp_path: Path) -> None:
    target = tmp_path / "listing.txt"
    write_text_file(target, "Zürich\nÜnï\n")
    assert target.read_bytes() == "Zürich\nÜnï\n".encode()


def test_header_filter_removes_the_named_secrets_and_pseudo_headers_only() -> None:
    headers = [
        ("Cookie", "a=1"),
        ("Set-Cookie", "b=2"),
        ("Authorization", "x"),
        ("Proxy-Authorization", "y"),
        (":path", "/"),
        ("Accept", "*/*"),
        ("Host", "api.example.invalid"),
        ("Sec-Fetch-Mode", "cors"),
    ]
    notes_view = filter_headers(headers)
    assert [n for n, _ in notes_view.kept] == ["Accept", "Host", "Sec-Fetch-Mode"]
    assert notes_view.removed_names == [
        "cookie",
        "set-cookie",
        "authorization",
        "proxy-authorization",
        ":path",
    ]
    request_view = filter_headers(headers, request_file=True)
    assert [n for n, _ in request_view.kept] == ["Accept"]
    assert len(request_view.removed) == 7


def test_mask_url_hides_secret_looking_parts_and_leaves_the_rest() -> None:
    plain = "https://api.example.invalid/v1/x?league=1&day=2"
    assert mask_url(plain) == plain
    masked = mask_url("https://user:pw@api.example.invalid/v1/x?league=1&api_key=ABCDEF123456")
    assert "pw" not in masked.split("@")[0]
    assert "ABCDEF123456" not in masked
    assert "league=1" in masked
