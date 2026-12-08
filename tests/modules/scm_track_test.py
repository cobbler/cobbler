"""
Test module to verify the functionality of the built-in scm_track plugin for Cobbler.
"""

from typing import TYPE_CHECKING, Any, Callable, Dict, List
from unittest.mock import MagicMock

import pytest

from cobbler.api import CobblerAPI
from cobbler.cexceptions import CX
from cobbler.modules import scm_track
from cobbler.settings import Settings

if TYPE_CHECKING:
    from pytest_mock import MockerFixture

AUTHOR = "Cobbler Project <cobbler.project@gmail.com>"
DATA_DIR = scm_track.DATA_DIR
ORIGINAL_DIR = "/original/working/dir"


@pytest.fixture(name="make_api")
def fixture_make_api() -> Callable[..., MagicMock]:
    """
    Return a factory that builds a mocked API with the given ``scm_track_*`` settings.
    """

    def _make_api(
        mode: str, enabled: bool = True, push_script: str = "/bin/true"
    ) -> MagicMock:
        settings_mock = MagicMock(name="scm_track_setting_mock", spec=Settings)
        settings_mock.scm_track_enabled = enabled
        settings_mock.scm_track_mode = mode
        settings_mock.scm_track_author = AUTHOR
        settings_mock.scm_push_script = push_script
        api = MagicMock(spec=CobblerAPI)
        api.settings.return_value = settings_mock
        return api

    return _make_api


@pytest.fixture(name="scm_env")
def fixture_scm_env(mocker: "MockerFixture") -> Dict[str, Any]:
    """
    Isolate the trigger from the file system and from real SCM binaries.

    The returned dict contains the mocks ``subprocess_call``, ``chdir``, ``getcwd`` and ``exists``. By default the
    repository is considered to be not initialized yet.
    """
    return {
        "subprocess_call": mocker.patch(
            "cobbler.utils.subprocess_call", return_value=0
        ),
        "chdir": mocker.patch("cobbler.modules.scm_track.os.chdir"),
        "getcwd": mocker.patch(
            "cobbler.modules.scm_track.os.getcwd",
            side_effect=[ORIGINAL_DIR, DATA_DIR],
        ),
        "exists": mocker.patch(
            "cobbler.modules.scm_track.os.path.exists", return_value=False
        ),
    }


def expected_calls(
    mocker: "MockerFixture", mode: str, push: str = "/bin/true"
) -> List[Any]:
    """
    Build the exact list of subprocess calls that is expected for a full run in the given mode.
    """
    if mode == "git":
        calls: List[Any] = [
            mocker.call(["git", "init"], shell=False),
            mocker.call(["git", "add", "--all", "collections"], shell=False),
            mocker.call(["git", "add", "--all", "templates"], shell=False),
            mocker.call(
                ["git", "commit", "-m", "API update", "--author", AUTHOR], shell=False
            ),
        ]
    else:
        calls: List[Any] = [
            mocker.call(["hg", "init"], shell=False),
            mocker.call(["hg", "add collections"], shell=False),
            mocker.call(["hg", "add templates"], shell=False),
            mocker.call(
                ["hg", "commit", "-m", "API update", "--user", AUTHOR], shell=False
            ),
        ]
    if push:
        calls.append(mocker.call(push.split(" "), shell=False))
    return calls


def test_register():
    """
    Test if the trigger registers with the correct ID.
    """
    # Arrange & Act
    result = scm_track.register()

    # Assert
    assert result == "/var/lib/cobbler/triggers/change/*"


def test_run_unsupported(make_api: Callable[..., MagicMock], scm_env: Dict[str, Any]):
    """
    Test that asserts that unsupported ``scm_track_mode`` options raise the correct exception.
    """
    # Arrange
    api = make_api("not-allowed")

    # Act & Assert
    with pytest.raises(CX):
        scm_track.run(api, None)
    scm_env["subprocess_call"].assert_not_called()


def test_run_disabled(make_api: Callable[..., MagicMock], scm_env: Dict[str, Any]):
    """
    Test that nothing happens when ``scm_track_enabled`` is false.
    """
    # Arrange
    api = make_api("git", enabled=False)

    # Act
    result = scm_track.run(api, None)

    # Assert
    assert result == 0
    scm_env["subprocess_call"].assert_not_called()
    scm_env["chdir"].assert_not_called()


@pytest.mark.parametrize("mode", ["git", "hg"])
def test_run(
    mocker: "MockerFixture",
    make_api: Callable[..., MagicMock],
    scm_env: Dict[str, Any],
    mode: str,
):
    """
    Test that asserts that the Git and Mercurial integrations issue exactly the expected commands.
    """
    # Arrange
    api = make_api(mode)

    # Act
    result = scm_track.run(api, None)

    # Assert
    assert result == 0
    assert scm_env["subprocess_call"].mock_calls == expected_calls(mocker, mode)
    # Regression: the snippets folder was removed in 4.0.0 and must not be added anymore.
    assert not any(
        "snippets" in str(call) for call in scm_env["subprocess_call"].mock_calls
    )
    assert scm_env["chdir"].mock_calls == [
        mocker.call(DATA_DIR),
        mocker.call(ORIGINAL_DIR),
    ]


@pytest.mark.parametrize("mode", ["GIT", "Git", "HG", "Hg"])
def test_run_mode_case_insensitive(
    mocker: "MockerFixture",
    make_api: Callable[..., MagicMock],
    scm_env: Dict[str, Any],
    mode: str,
):
    """
    Test that ``scm_track_mode`` is matched case-insensitively.
    """
    # Arrange
    api = make_api(mode)

    # Act
    result = scm_track.run(api, None)

    # Assert
    assert result == 0
    assert scm_env["subprocess_call"].mock_calls == expected_calls(mocker, mode.lower())


@pytest.mark.parametrize("mode", ["git", "hg"])
def test_run_skips_init_when_repo_exists(
    mocker: "MockerFixture",
    make_api: Callable[..., MagicMock],
    scm_env: Dict[str, Any],
    mode: str,
):
    """
    Test that an already initialized repository is not initialized again.
    """
    # Arrange
    api = make_api(mode)
    scm_env["exists"].return_value = True

    # Act
    scm_track.run(api, None)

    # Assert
    assert scm_env["subprocess_call"].mock_calls == expected_calls(mocker, mode)[1:]
    scm_env["exists"].assert_called_once_with(f"{DATA_DIR}/.{mode}")


@pytest.mark.parametrize("mode", ["git", "hg"])
def test_run_without_push_script(
    mocker: "MockerFixture",
    make_api: Callable[..., MagicMock],
    scm_env: Dict[str, Any],
    mode: str,
):
    """
    Test that no push command is executed when ``scm_push_script`` is empty.
    """
    # Arrange
    api = make_api(mode, push_script="")

    # Act
    scm_track.run(api, None)

    # Assert
    assert scm_env["subprocess_call"].mock_calls == expected_calls(
        mocker, mode, push=""
    )


@pytest.mark.parametrize("mode", ["git", "hg"])
def test_run_push_script_with_arguments(
    mocker: "MockerFixture",
    make_api: Callable[..., MagicMock],
    scm_env: Dict[str, Any],
    mode: str,
):
    """
    Test that the push script is split into the executable and its arguments.
    """
    # Arrange
    api = make_api(mode, push_script="/usr/bin/push --force origin")

    # Act
    scm_track.run(api, None)

    # Assert
    assert scm_env["subprocess_call"].mock_calls[-1] == mocker.call(
        ["/usr/bin/push", "--force", "origin"], shell=False
    )


@pytest.mark.parametrize("mode", ["git", "hg"])
def test_run_chdir_failure(
    make_api: Callable[..., MagicMock], scm_env: Dict[str, Any], mode: str
):
    """
    Test that a working directory that differs from the data directory after ``chdir`` aborts the run.
    """
    # Arrange
    api = make_api(mode)
    scm_env["getcwd"].side_effect = [ORIGINAL_DIR, ORIGINAL_DIR]

    # Act & Assert
    with pytest.raises(CX, match=rf'"{DATA_DIR}".*"{ORIGINAL_DIR}"'):
        scm_track.run(api, None)
    scm_env["subprocess_call"].assert_not_called()
