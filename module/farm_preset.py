"""Optional launcher for a host-provided Mirror Dungeon speed preset."""

import subprocess
from pathlib import Path

from module.logger import log
from module.mirror_resume import safe_mirror_profile
from module.my_error.my_error import cannotOperateGameError
from module.platform_compat import IS_LINUX

CONNECTOR = Path("/usr/local/libexec/aalc-farm-speed")


class FarmPreset:
    def __init__(self):
        self._armed = False

    @staticmethod
    def _call(action: str) -> str:
        try:
            result = subprocess.run(
                ["/usr/bin/sudo", "-n", str(CONNECTOR), action],
                capture_output=True,
                text=True,
                check=True,
                timeout=30,
            )
        except subprocess.CalledProcessError as exc:
            if exc.returncode == 75:
                raise cannotOperateGameError("检测到手动打开的 OpenSpeedy，请先退出它再启动 AALC 任务") from exc
            raise cannotOperateGameError(f"镜牢预设不可用（{action}），请检查云机上的预设服务") from exc
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise cannotOperateGameError(f"无法调用镜牢预设（{action}）") from exc
        return result.stdout.strip()

    def prepare(self, cfg, stop_game) -> None:
        if not IS_LINUX or cfg.simulator:
            return
        enabled = bool(cfg.get_value("mirror_use_external_2x", False))
        boost = enabled and safe_mirror_profile(cfg) and not cfg.re_claim_rewards
        if not CONNECTOR.is_file():
            if boost:
                raise cannotOperateGameError("云机没有安装镜牢预设连接器，请选原速或检查安装")
            return
        baseline = self._call("normal")
        if baseline not in {"normal", "restart"}:
            raise cannotOperateGameError("镜牢预设连接器返回未知状态")
        if boost:
            self._call("check")
        if boost or baseline == "restart":
            # The external preset is per game session. Close only Limbus so
            # that the next launch has a known timing state.
            if not stop_game():
                raise cannotOperateGameError("无法为新任务重置 Limbus 会话，请停止 Steam 库中的游戏后重试")
            self._call("cleaned")
        if boost:
            # Record ownership before calling out so failures and interruption
            # still clear the arm flag in close().
            self._armed = True
            self._call("boost")
            log.info("镜牢 2× 预设服务已就绪，等待 Limbus 启动")
        elif enabled and cfg.mirror:
            log.info("仅跳过合成与额外领奖的单独刷牢可使用 2×；本次使用原速")

    def close(self) -> None:
        if not self._armed:
            return
        try:
            self._call("release")
        except cannotOperateGameError as exc:
            log.warning(f"停止镜牢预设失败：{exc}；下次任务启动前将重新检查")
        else:
            self._armed = False
