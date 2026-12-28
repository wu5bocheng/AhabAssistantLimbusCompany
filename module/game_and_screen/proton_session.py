"""Lifecycle of one Steam game, separate from Steam and other Wine prefixes."""

import os
from pathlib import PurePosixPath, PureWindowsPath
from time import monotonic, time

import psutil

from module.platform_compat import open_uri

_PROCESS_GONE = (psutil.NoSuchProcess, psutil.AccessDenied)
_LAUNCHERS = {"steam-runtime-launch-client", "reaper", "srt-bwrap", "pv-adverb", "steam.exe", "python3"}
LAUNCH_GRACE = 45


class ProtonSession:
    def __init__(self, app_id: str, executable: str):
        self.app_id = app_id
        self.executable = PureWindowsPath(executable).name.casefold()
        self._launch_requested_at = None

    def _is_game(self, proc):
        name = proc.info["name"].casefold()
        return bool(self.executable and name in (self.executable, self.executable[:15]))

    def _processes(self):
        uid = os.getuid()
        for proc in psutil.process_iter(["name", "status", "uids"]):
            info = proc.info
            if (
                info["uids"] is not None
                and info["uids"].real == uid
                and info["name"]
                and info["status"] not in (None, psutil.STATUS_ZOMBIE)
            ):
                yield proc

    def game_processes(self):
        return [p for p in self._processes() if self._is_game(p)]

    def _belongs_to_app(self, env):
        return self.app_id in (env.get("SteamAppId"), env.get("SteamGameId"))

    def _has_game_prefix(self, env):
        prefix = PurePosixPath(env.get("WINEPREFIX", ""))
        return prefix.is_absolute() and prefix.parts[-3:] == ("compatdata", self.app_id, "pfx")

    def _is_launcher(self, proc, env):
        # Only an exact executable argument with the matching Steam App ID.
        return (
            proc.info["name"].casefold() in _LAUNCHERS
            and self._belongs_to_app(env)
            and any(PureWindowsPath(arg).name.casefold() == self.executable for arg in proc.cmdline()[1:])
        )

    def launching(self):
        for proc in self._processes():
            if proc.info["name"].casefold() not in _LAUNCHERS:
                continue
            try:
                if time() - proc.create_time() < LAUNCH_GRACE and self._is_launcher(proc, proc.environ()):
                    return True
            except _PROCESS_GONE:
                continue
        return False

    def _residue(self):
        for proc in self._processes():
            if self._is_game(proc):
                continue
            try:
                env = proc.environ()
                if self._belongs_to_app(env) and (self._has_game_prefix(env) or self._is_launcher(proc, env)):
                    yield proc
            except _PROCESS_GONE:
                continue

    @staticmethod
    def _stop(processes, grace=5):
        if not processes:
            return True
        for proc in processes:
            try:
                proc.terminate()
            except _PROCESS_GONE:
                continue
        _, pending = psutil.wait_procs(processes, timeout=grace)
        for proc in pending:
            try:
                proc.kill()
            except _PROCESS_GONE:
                continue
        _, pending = psutil.wait_procs(pending, timeout=2)
        return not pending

    def _stop_residue(self, residue, logger):
        if residue:
            logger.info(f"清理 Steam App {self.app_id} 的 Proton 残留进程（{len(residue)} 个）")
        return self._stop(residue, grace=3)

    def cleanup(self, logger):
        residue = list(self._residue())
        if self.game_processes() or self.launching():
            return False
        return self._stop_residue(residue, logger)

    def start(self, logger, game_url: str) -> bool:
        if self.game_processes() or self.launching():
            return True
        now = monotonic()
        if self._launch_requested_at is not None and now - self._launch_requested_at < LAUNCH_GRACE:
            return True
        try:
            if not self.cleanup(logger):
                return bool(self.game_processes()) or self.launching()
            open_uri(game_url)
            self._launch_requested_at = monotonic()
            logger.info("使用steam命令启动游戏")
            return True
        except Exception as e:
            logger.error(f"启动 Steam 游戏失败: {e}")
            return False

    def stop(self, logger):
        self._launch_requested_at = None
        # Snapshot before stopping the main process, so a new Steam launch
        # started during shutdown is not swept up as part of the old session.
        current_game = self.game_processes()
        if not current_game and self.launching():
            return False
        residue = list(self._residue())
        if not self._stop(current_game) or self.game_processes():
            return False
        return self._stop_residue(residue, logger)
