"""Guards for `render.yaml` after A12a step 3. They only read the file; nothing is deployed.

The file is read as text (no YAML library is a dependency). The scheduler switch must stay
`"false"` in git: Render applies a plain `value:` variable on the next sync, so `true` here would
switch the scheduler on with a push (see docs/BUILD_LOG.md, "A12a step 1").
"""

import re
from pathlib import Path

from fanfeed.config.service import load_service_settings

ROOT = Path(__file__).resolve().parents[2]
SWITCH = "FANFEED_SCHEDULER_ENABLED"
KEY_LINE = re.compile(r"^\s*-\s+key:\s*(?P<key>\S+)\s*$")
FIELD_LINE = re.compile(r"^\s+(?P<name>value|sync):\s*(?P<text>.*?)\s*$")


def blueprint_text() -> str:
    return (ROOT / "render.yaml").read_text(encoding="utf-8")


def env_vars() -> dict[str, dict[str, str]]:
    """Each variable of the file as {key: {"value": text, "sync": text}}, comments skipped."""
    found: dict[str, dict[str, str]] = {}
    current: dict[str, str] | None = None
    for line in blueprint_text().splitlines():
        if line.lstrip().startswith("#"):
            continue
        key_match = KEY_LINE.match(line)
        if key_match:
            current = found.setdefault(key_match["key"], {})
            continue
        field_match = FIELD_LINE.match(line)
        if field_match and current is not None:
            current[field_match["name"]] = field_match["text"]
    return found


def test_one_service_on_the_free_plan_with_the_same_health_check() -> None:
    text = blueprint_text()
    assert len(re.findall(r"^\s*-\s+type:\s", text, re.MULTILINE)) == 1
    assert re.search(r"^\s*-\s+type:\s*web\s*$", text, re.MULTILINE)
    assert re.search(r"^\s*plan:\s*free\s*$", text, re.MULTILINE)
    assert re.search(r"^\s*runtime:\s*docker\s*$", text, re.MULTILINE)
    assert re.search(r"^\s*dockerfilePath:\s*\./Dockerfile\s*$", text, re.MULTILINE)
    assert re.search(r"^\s*healthCheckPath:\s*/health\s*$", text, re.MULTILINE)
    assert len(re.findall(r"^\s*healthCheckPath:", text, re.MULTILINE)) == 1


def test_the_earlier_variables_are_all_still_there() -> None:
    variables = env_vars()
    assert variables["FANFEED_ENVIRONMENT"]["value"] == "production"
    assert variables["FANFEED_LOG_LEVEL"]["value"] == "INFO"
    assert variables["DATABASE_URL"] == {"sync": "false"}


def test_the_scheduler_switch_is_present_and_false() -> None:
    variables = env_vars()
    assert SWITCH in variables
    assert variables[SWITCH] == {"value": '"false"'}
    assert len(re.findall(rf"^\s*-\s+key:\s*{SWITCH}\s*$", blueprint_text(), re.MULTILINE)) == 1


def test_the_value_in_the_file_reads_as_scheduler_off_in_the_settings() -> None:
    raw = env_vars()[SWITCH]["value"].strip('"')
    settings = load_service_settings("production", {SWITCH: raw})
    assert settings.scheduler_enabled is False


def test_the_file_never_switches_on_the_development_sample_mode() -> None:
    assert "FANFEED_SOURCES_FROM_SAMPLES" not in env_vars()


def test_the_file_says_how_the_switch_is_turned_on_and_off() -> None:
    text = blueprint_text()
    comment_lines = [line for line in text.splitlines() if line.lstrip().startswith("#")]
    comments = " ".join(comment_lines)
    assert '"true"' in comments
    assert '"false"' in comments
    assert "Owner steps for next build" in comments


def test_no_secret_value_is_in_the_file() -> None:
    text = blueprint_text()
    assert not re.search(r"postgres(?:ql)?(?:\+\w+)?://", text, re.IGNORECASE)
    assert not re.search(r"://[^\s/@]+:[^\s/@]+@", text)
    assert not re.search(r"\beyJ[A-Za-z0-9_-]{10,}", text)  # a JWT, such as a Supabase key
    assert not re.search(r"\b(?:sk|pk|rk)_[A-Za-z0-9_]{10,}", text)
    assert not re.search(r"[A-Za-z0-9+/_=-]{32,}", text)  # any long key-like token
    assert not re.search(r"(?:password|secret|token|api_?key)\s*[:=]\s*\S", text, re.IGNORECASE)
    for name, fields in env_vars().items():
        if name == "DATABASE_URL":
            assert "value" not in fields
