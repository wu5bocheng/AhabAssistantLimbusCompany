from types import SimpleNamespace
from unittest.mock import Mock

import psutil

from module.game_and_screen import proton_session as proton

APP = "1973530"
EXE = "LimbusCompany.exe"
PREFIX = f"/library/steamapps/compatdata/{APP}/pfx"


def _process(name, *, env=None, args=(), started=10, uid=1000, status=psutil.STATUS_SLEEPING):
    return Mock(
        info={"name": name, "status": status, "uids": SimpleNamespace(real=uid)},
        environ=Mock(return_value=env or {}),
        cmdline=Mock(return_value=[name, *args]),
        create_time=Mock(return_value=started),
    )


def _session(monkeypatch, processes):
    monkeypatch.setattr(proton.os, "getuid", lambda: 1000, raising=False)
    monkeypatch.setattr(proton, "time", lambda: 200)
    monkeypatch.setattr(proton.psutil, "process_iter", lambda attrs: iter(processes))
    monkeypatch.setattr(proton.psutil, "wait_procs", lambda procs, timeout: (procs, []))
    return proton.ProtonSession(APP, EXE)


def test_stale_launchers_do_not_count_as_game_and_cleanup_is_scoped(monkeypatch):
    app_env = {"SteamAppId": APP, "WINEPREFIX": PREFIX}
    wine = _process("wineserver", env=app_env)
    booster = _process("OpenSpeedy.exe", env=app_env)
    wrapper = _process("reaper", env={"SteamAppId": APP}, args=[f"/steamapps/common/Limbus/{EXE}"])
    other_wine = _process("wineserver", env={**app_env, "SteamAppId": "123"})
    other_prefix = _process("wineserver", env={**app_env, "WINEPREFIX": "/home/user/.wine"})
    steam = _process("steam", env={"SteamAppId": APP}, args=[EXE])
    mock_launcher = _process("python3", env={"SteamAppId": APP}, args=[f"{EXE}.log"])
    zombie = _process(EXE[:15], env=app_env, status=psutil.STATUS_ZOMBIE)
    another_user = _process("wineserver", env=app_env, uid=1001)
    expected = [wine, booster, wrapper]
    untouched = [other_wine, other_prefix, steam, mock_launcher, zombie, another_user]

    session = _session(monkeypatch, expected + untouched)
    assert session.game_processes() == []
    assert not session.launching()
    assert session.cleanup(Mock())
    for proc in expected:
        proc.terminate.assert_called_once()
    for proc in untouched:
        proc.terminate.assert_not_called()


def test_cleanup_does_not_interrupt_a_new_launch_or_live_game(monkeypatch):
    wrapper = _process("reaper", env={"SteamAppId": APP}, args=[EXE], started=195)
    wine = _process("wineserver", env={"SteamAppId": APP, "WINEPREFIX": PREFIX})
    processes = [wrapper, wine]
    session = _session(monkeypatch, processes)
    assert session.launching()
    assert not session.cleanup(Mock())

    processes[:] = [wine, _process(EXE[:15])]
    assert session.game_processes() == processes[1:]
    assert not session.cleanup(Mock())
    wine.terminate.assert_not_called()
    wrapper.terminate.assert_not_called()


def test_launch_grace_prevents_duplicate_steam_requests_and_resets_on_stop(monkeypatch):
    session = _session(monkeypatch, [])
    logger = Mock()
    launch = Mock()
    clock = [100]
    monkeypatch.setattr(proton, "monotonic", lambda: clock[0])
    monkeypatch.setattr(proton, "open_uri", launch)
    url = f"steam://rungameid/{APP}"

    assert session.start(logger, url)
    clock[0] += 1
    assert session.start(logger, url)
    launch.assert_called_once_with(url)
    assert session.stop(logger)
    assert session.start(logger, url)
    assert launch.call_count == 2
