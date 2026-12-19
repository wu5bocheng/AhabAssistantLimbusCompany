import os
from time import monotonic, sleep, time

import psutil

from module.config import cfg
from module.platform_compat import IS_LINUX, IS_WINDOWS, open_uri
from utils.singletonmeta import SingletonMeta

from .proton_session import LAUNCH_GRACE, ProtonSession


class Game(metaclass=SingletonMeta):
    def __init__(self, logger):
        self.game_path = cfg.game_path
        self.game_url = "steam://rungameid/1973530"
        self.log = logger
        self.process_name = cfg.game_process_name
        self.game_path_exists = True
        self.last_check_time = None
        self.check_in_short_time = 0
        self._session = ProtonSession("1973530", self.process_name) if IS_LINUX else None
        self._launch_requested_at = None

    def check_game_alive(self):
        """判断游戏本体是否运行；Steam/Proton 启动器不算游戏进程。"""
        if self._session is not None:
            return bool(self._session.game_processes())
        if IS_WINDOWS:
            import win32gui

        for proc in psutil.process_iter(["name"]):
            try:
                if self.process_name in (proc.info["name"] or ""):
                    if not IS_WINDOWS or win32gui.FindWindow("UnityWndClass", cfg.game_title_name):
                        self.log.debug(f"游戏已启动：{self.process_name}，进程ID：{proc.pid}")
                        return True
                    if time() - proc.create_time() < 180:
                        return True
                    self.log.warning(f"发现无窗口的僵尸游戏进程 {proc.pid}，正在清理")
                    proc.kill()
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                # 忽略已终止、无权限或僵尸进程
                continue
        return False

    def start_game(self) -> bool:
        """启动游戏"""
        if self._session is not None:
            return self._start_proton_game()
        if self.check_game_alive():
            if self.last_check_time is None or time() - self.last_check_time > 60:
                self.last_check_time = time()
                self.check_in_short_time = 0
            else:
                self.check_in_short_time += 1
            if self.check_in_short_time > 5:
                from tasks.base.retry import kill_game

                kill_game()
                self.check_in_short_time = 0
            else:
                return True

        if not os.path.exists(self.game_path):
            self.log.error(f"游戏路径不存在：{self.game_path}，使用steam命令启动...")
            self.game_path_exists = False

        try:
            # 调用系统协议处理器打开 steam:// 链接（触发 Steam 启动游戏）
            open_uri(self.game_url)
            self.log.info("使用steam命令启动游戏")
            sleep(5)
            # Linux 下直接启动 exe 需要 Proton，只能依赖 Steam，跳过路径兜底
            if not self.check_game_alive() and self.game_path_exists and IS_WINDOWS:
                from module.platform_compat import open_path

                open_path(self.game_path)
                self.log.info(f"游戏启动：{self.game_path}")
            return True
        except Exception as e:
            self.log.error(f"启动游戏时发生错误：{e}")
        return False

    def _start_proton_game(self) -> bool:
        if self.check_game_alive() or self._session.launching():
            return True
        now = monotonic()
        if self._launch_requested_at is not None and now - self._launch_requested_at < LAUNCH_GRACE:
            return True
        try:
            if not self._session.cleanup(self.log):
                return self.check_game_alive() or self._session.launching()
            open_uri(self.game_url)
            self._launch_requested_at = monotonic()
            self.log.info("使用steam命令启动游戏")
            return True
        except Exception as e:
            self.log.error(f"启动 Steam 游戏失败: {e}")
            return False

    def stop_proton_game(self) -> bool:
        """关闭游戏与该 Steam App 的 Wine 残留，不关闭 Steam 客户端。"""
        self._launch_requested_at = None
        return self._session.stop(self.log)
