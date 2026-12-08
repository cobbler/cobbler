"""
Check that the ``scm_track`` trigger commits the Cobbler data directory with a real Git binary.
"""

import pathlib
import subprocess
from typing import TYPE_CHECKING, List
from unittest.mock import MagicMock

import pytest

from cobbler.api import CobblerAPI
from cobbler.modules import scm_track
from cobbler.settings import Settings

if TYPE_CHECKING:
    from pytest_mock import MockerFixture

AUTHOR_NAME = "Cobbler Project"
AUTHOR_EMAIL = "cobbler.project@gmail.com"
AUTHOR = f"{AUTHOR_NAME} <{AUTHOR_EMAIL}>"


def run_git(data_dir: pathlib.Path, *args: str) -> str:
    """
    Run a Git command inside the data directory and return its stdout.
    """
    return subprocess.run(
        ["git", *args], cwd=data_dir, check=True, capture_output=True, text=True
    ).stdout


def committed_files(data_dir: pathlib.Path, revision: str) -> List[str]:
    """
    Return the sorted list of files that were touched by the given revision.
    """
    output = run_git(
        data_dir, "show", "--name-only", "--pretty=format:", "--no-renames", revision
    )
    return sorted(line for line in output.splitlines() if line)


def make_api(push_script: str = "") -> MagicMock:
    """
    Build a mocked API that enables the Git tracking.
    """
    settings_mock = MagicMock(name="scm_track_git_setting_mock", spec=Settings)
    settings_mock.scm_track_enabled = True
    settings_mock.scm_track_mode = "git"
    settings_mock.scm_track_author = AUTHOR
    settings_mock.scm_push_script = push_script
    api = MagicMock(spec=CobblerAPI)
    api.settings.return_value = settings_mock
    return api


@pytest.fixture(name="data_dir")
def fixture_data_dir(
    tmp_path: pathlib.Path,
    mocker: "MockerFixture",
    monkeypatch: pytest.MonkeyPatch,
) -> pathlib.Path:
    """
    Create a fake Cobbler data directory and point the trigger to it. The current working directory is restored after
    the test.
    """
    data = (tmp_path / "cobbler").resolve()
    for folder in ("collections", "templates", "snippets"):
        (data / folder).mkdir(parents=True)
        (data / folder / f"{folder}.json").write_text("{}", encoding="utf-8")
    mocker.patch.object(scm_track, "DATA_DIR", str(data))
    # Isolate Git from any configuration of the user or the CI runner
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/dev/null")
    monkeypatch.setenv("GIT_COMMITTER_NAME", AUTHOR_NAME)
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", AUTHOR_EMAIL)
    monkeypatch.chdir(tmp_path)
    return data


@pytest.mark.integration
def test_git_first_run_commits_tracked_folders(data_dir: pathlib.Path):
    """
    Check that the first run initializes the repository and commits only the collections and templates.
    """
    # Arrange
    original_cwd = pathlib.Path.cwd()

    # Act
    result = scm_track.run(make_api(), None)

    # Assert
    assert result == 0
    assert pathlib.Path.cwd() == original_cwd
    assert run_git(data_dir, "rev-list", "--count", "HEAD").strip() == "1"
    assert committed_files(data_dir, "HEAD") == [
        "collections/collections.json",
        "templates/templates.json",
    ]
    assert run_git(data_dir, "log", "-1", "--format=%an <%ae>%n%s").splitlines() == [
        AUTHOR,
        "API update",
    ]


@pytest.mark.integration
def test_git_second_run_commits_only_changes(data_dir: pathlib.Path):
    """
    Check that a later run commits just the modified files and does not re-initialize the repository.
    """
    # Arrange
    scm_track.run(make_api(), None)
    (data_dir / "collections" / "collections.json").write_text(
        '{"changed": true}', encoding="utf-8"
    )
    (data_dir / "templates" / "new.tpl").write_text("new", encoding="utf-8")

    # Act
    result = scm_track.run(make_api(), None)

    # Assert
    assert result == 0
    assert run_git(data_dir, "rev-list", "--count", "HEAD").strip() == "2"
    assert committed_files(data_dir, "HEAD") == [
        "collections/collections.json",
        "templates/new.tpl",
    ]


@pytest.mark.integration
def test_git_run_without_changes(data_dir: pathlib.Path):
    """
    Check that a run without any modification neither fails nor creates an empty commit.
    """
    # Arrange
    scm_track.run(make_api(), None)

    # Act
    result = scm_track.run(make_api(), None)

    # Assert
    assert result == 0
    assert run_git(data_dir, "rev-list", "--count", "HEAD").strip() == "1"


@pytest.mark.integration
def test_git_push_script_runs_in_data_dir(
    data_dir: pathlib.Path, tmp_path: pathlib.Path
):
    """
    Check that the push script is executed after the commit with the data directory as working directory.
    """
    # Arrange
    marker = tmp_path / "marker"
    script = tmp_path / "push.sh"
    script.write_text(f"#!/bin/sh\npwd > {marker}\ngit rev-parse HEAD >> {marker}\n")
    script.chmod(0o755)

    # Act
    result = scm_track.run(make_api(push_script=str(script)), None)

    # Assert
    assert result == 0
    pwd, head = marker.read_text(encoding="utf-8").splitlines()
    assert pwd == str(data_dir)
    assert head == run_git(data_dir, "rev-parse", "HEAD").strip()
