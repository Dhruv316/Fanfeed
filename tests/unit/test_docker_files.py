"""Guards for the deployment files. They only read text; nothing is built or deployed."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FROM_PYTHON = re.compile(
    r"^FROM\s+python:(?P<version>\d+(?:\.\d+){1,2})(?:-[\w.]+)?(?:\s+AS\s+\w+)?\s*$",
    re.MULTILINE | re.IGNORECASE,
)


def dockerfile_text() -> str:
    return (ROOT / "Dockerfile").read_text(encoding="utf-8")


def test_dockerfile_python_version_equals_python_version_file() -> None:
    pinned = (ROOT / ".python-version").read_text(encoding="utf-8").strip()
    matches = FROM_PYTHON.findall(dockerfile_text())
    assert matches, "Dockerfile has no 'FROM python:<version>' line"
    for version in matches:
        assert version == pinned, f"Dockerfile uses {version}, .python-version says {pinned}"


def test_dockerfile_pins_uv_and_installs_from_the_lockfile_without_dev() -> None:
    text = dockerfile_text()
    assert re.search(r"ghcr\.io/astral-sh/uv:\d+\.\d+\.\d+\s", text)
    assert "uv sync --locked --no-dev" in text
    assert "latest" not in text


def test_dockerfile_runs_as_non_root_with_an_exec_form_command() -> None:
    lines = [line.strip() for line in dockerfile_text().splitlines()]
    users = [line for line in lines if line.upper().startswith("USER ")]
    assert users
    assert users[-1].split()[1] not in {"root", "0"}
    commands = [line for line in lines if line.upper().startswith("CMD ")]
    assert len(commands) == 1
    assert commands[0].startswith('CMD ["')


def test_dependency_layer_comes_before_the_source_is_copied() -> None:
    text = dockerfile_text()
    assert text.index("--no-install-project") < text.index("COPY src")


def test_dockerignore_keeps_secrets_and_clutter_out_of_the_image() -> None:
    entries = {
        line.strip()
        for line in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }
    for required in (".git", ".venv", ".env", "tests", "docs"):
        assert required in entries


def test_render_blueprint_has_one_free_docker_service_with_a_health_check() -> None:
    text = (ROOT / "render.yaml").read_text(encoding="utf-8")
    assert len(re.findall(r"^\s*-\s+type:\s", text, re.MULTILINE)) == 1
    assert re.search(r"^\s*plan:\s*free\s*$", text, re.MULTILINE)
    assert re.search(r"^\s*runtime:\s*docker\s*$", text, re.MULTILINE)
    assert re.search(r"^\s*healthCheckPath:\s*/health\s*$", text, re.MULTILINE)
