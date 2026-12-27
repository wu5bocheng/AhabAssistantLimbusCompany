import random
from datetime import datetime
from threading import Event
from time import sleep, time

from playsound3 import playsound

from module.automation import auto
from module.config import TeamSetting, cfg
from module.daily_lux_ledger import DailyLuxLedger
from module.decorator.decorator import begin_and_finish_time_log
from module.game_and_screen import game_process, screen
from module.logger import log
from module.lux_run import MAX_LUX_RUNS, LuxOutcome, LuxResult
from module.lux_team import mirror_lux_team
from module.mirror_resume import MAX_MIRROR_ROUNDS, safe_mirror_profile
from module.my_error.my_error import cannotOperateGameError, unableToFindTeamError
from module.platform_compat import IS_LINUX, IS_WINDOWS
from module.system_actions import (
    execute_after_completion,
    get_after_completion_config,
)
from tasks.base.back_init_menu import back_init_menu
from tasks.base.make_enkephalin_module import (
    lunacy_to_enkephalin,
    make_enkephalin_module,
)
from tasks.base.retry_monitor import retry_monitor
from tasks.base.task_hooks import TaskHooks, get_task_hooks
from tasks.battle import battle
from tasks.daily.get_prize import get_mail_prize, get_pass_prize
from tasks.daily.lux_evidence import CONFIRM, preserve_result
from tasks.daily.luxcavation import EXP_luxcavation, thread_luxcavation
from tasks.mirror.mirror import Mirror
from tasks.teams.team_formation import select_battle_team
from utils.path_manager import path_manager
from utils.utils import calculate_the_teams, check_hard_mirror_time, get_day_of_week

DAILY_LUX_BUDGET_V1 = True


LUX_LABELS = {"EXP": "经验本", "thread": "纽本"}


def _run_lux_once(kind, index, total, *, ledger=None):
    label = LUX_LABELS[kind]
    log.info(f"开始执行 一次{label}")
    navigate = EXP_luxcavation if kind == "EXP" else thread_luxcavation
    team = None
    token = None
    level = None
    roster = None

    def reserve():
        nonlocal token
        if ledger is None:
            return True
        token = ledger.reserve(kind, total)
        return token is not None

    try:
        if cfg.lux_follow_mirror_team:
            try:
                from_mirror = mirror_lux_team(cfg.config.teams, cfg.teams_active_queue, cfg.hard_mirror)
            except ValueError as exc:
                raise unableToFindTeamError(str(exc)) from exc
            team, roster = from_mirror.game_team, from_mirror.roster
            log.info(f"刷本选队：沿用镜牢配置 #{from_mirror.slot}，游戏内编队 #{team}")
        elif kind == "EXP" and cfg.targeted_teaming_EXP:
            team = cfg.get_value(f"EXP_day_{calculate_the_teams()}")
        elif kind == "thread" and cfg.targeted_teaming_thread:
            team = cfg.get_value(f"thread_day_{get_day_of_week()}")
        else:
            team = cfg.daily_teams
        level = navigate(1)
        if not select_battle_team(team):
            raise unableToFindTeamError(f"未验证队伍 #{team}")
        log.info(f"{label} {index}/{total}：等级 {level or '未识别'}，已选择队伍 #{team}")
        if not battle.to_lux_battle(reserve, roster=roster):
            result = preserve_result(kind, LuxOutcome.UNKNOWN, "未确认开始出战")
        else:
            result = battle.fight(lux_kind=kind)
            if not isinstance(result, LuxResult):
                result = preserve_result(kind, LuxOutcome.UNKNOWN, "没有收到副本结算结果")
    except (cannotOperateGameError, unableToFindTeamError) as exc:
        result = preserve_result(kind, LuxOutcome.UNKNOWN, str(exc))

    if token and result.outcome in (LuxOutcome.VICTORY, LuxOutcome.DEFEAT):
        ledger.record(token, kind, result.outcome)
    status = {
        LuxOutcome.VICTORY: "胜利", LuxOutcome.DEFEAT: "失败", LuxOutcome.UNKNOWN: "未确认",
    }[result.outcome]
    log.info(
        f"刷本结算：{label} {index}/{total}，等级 {level or '未识别'}，队伍 #{team or '未选定'}，"
        f"{status}（{result.reason}），截图 {result.screenshot or '未保存'}"
    )
    if result.outcome is LuxOutcome.VICTORY:
        if not auto.click_element(CONFIRM, model="clam"):
            log.warning("已记录胜利，但未确认点击结算按钮")
        log.info(f"结束执行 一次{label}")
    return result


def _run_lux_only(kind, total):
    label = LUX_LABELS[kind]
    log.info(f"开始单独刷{label}：计划 {total} 次")
    if auto.take_screenshot() is None or any(
        auto.find_element(marker, model="clam") for marker in (
            CONFIRM, "battle/turn_assets.png", "battle/pause_assets.png", "battle/dead_all.png",
        )
    ):
        raise cannotOperateGameError("未确认游戏空闲，请先处理当前战斗或结算")
    if not back_init_menu(allow_restart=False):
        raise cannotOperateGameError("未能返回游戏主界面")
    wins = 0
    for index in range(1, total + 1):
        result = _run_lux_once(kind, index, total)
        if result.outcome is not LuxOutcome.VICTORY:
            log.warning(f"单独刷{label}中止：确认胜利 {wins}/{total}，第 {index} 次结果为 {result.outcome}")
            raise cannotOperateGameError(f"{label}第 {index} 次未确认获胜，保留现场")
        wins += 1
        if index < total and not back_init_menu(allow_restart=False):
            raise cannotOperateGameError(f"{label}已确认胜利 {wins}/{total}，无法返回主界面续刷")
    log.info(f"单独刷{label}结束：确认胜利 {wins}/{total}")


def prepare_auto_hard_mirror():
    if not cfg.auto_hard_mirror:
        return
    once = cfg.auto_hard_mirror_once
    if check_hard_mirror_time():
        chance = 1 if once else 3
        log.info(f"检测到新的困牢周期，设置困牢次数为{chance}")
        cfg.set_value("last_auto_change", datetime.now().timestamp())
        cfg.set_value("hard_mirror_chance", chance)
        cfg.set_value("hard_mirror", True)
        cfg.save(instant=True)
    elif once:
        # Keep the pending weekly round across process/host restarts.
        chance = min(1, max(0, cfg.hard_mirror_chance))
        if cfg.hard_mirror_chance != chance or bool(cfg.hard_mirror) != bool(chance):
            cfg.set_value("hard_mirror_chance", chance)
            cfg.set_value("hard_mirror", bool(chance))
            cfg.save(instant=True)


def complete_auto_hard_mirror():
    if cfg.hard_mirror and cfg.auto_hard_mirror:
        chance = max(0, cfg.hard_mirror_chance - 1)
        cfg.set_value("hard_mirror_chance", chance)
        if chance == 0:
            cfg.set_value("hard_mirror", False)
            if cfg.auto_hard_mirror_once:
                log.info("本周困牢已完成，后续切换普牢")
        cfg.save(instant=True)


@begin_and_finish_time_log(task_name="一次镜牢")
# 一次镜牢的过程
def onetime_mir_process(team_setting: TeamSetting, team_num: int):
    # 进行一次镜牢
    try:
        mirror_adventure = Mirror(team_setting, team_num)
        return mirror_adventure.run()
    except cannotOperateGameError:
        raise
    except Exception as e:
        log.exception(f"镜牢行动出错: {e}")
        return False


def to_get_reward():
    if not (cfg.claim_mission_rewards or cfg.claim_battle_pass_rewards or cfg.claim_mail_rewards):
        return
    back_init_menu()
    if cfg.claim_mission_rewards or cfg.claim_battle_pass_rewards:
        if not get_pass_prize(claim_missions=cfg.claim_mission_rewards, claim_rewards=cfg.claim_battle_pass_rewards):
            return
        back_init_menu()
    if cfg.claim_mail_rewards:
        get_mail_prize()
        back_init_menu()


def init_game():
    log.debug("初始化游戏")
    if cfg.simulator:
        if cfg.simulator_type == 0 and IS_WINDOWS:
            mumu_instance_number = 0
            if cfg.simulator_port == 0 and cfg.mumu_instance_number == -1:
                log.info("未设置模拟器端口或实例编号，使用默认mumu模拟器")
            elif cfg.simulator_port != 0:
                if cfg.simulator_port == 16384 or (cfg.simulator_port - 16384) % 32 == 0:
                    mumu_instance_number = 0 if cfg.simulator_port == 16384 else (cfg.simulator_port - 16384) // 32
                    log.debug(f"使用mumu模拟器实例号为 {mumu_instance_number}")
                else:
                    log.info("设置的模拟器端口非常用默认端口，使用默认mumu模拟器")
            elif cfg.mumu_instance_number != -1:
                mumu_instance_number = cfg.mumu_instance_number
            log.debug(
                f"init_game: 模拟器类型=Mumu, 实例编号={mumu_instance_number}, "
                f"simulator_port={cfg.simulator_port}, mumu_instance_number={cfg.mumu_instance_number}"
            )
            from module.automation.input_handlers.simulator.mumu_control import (
                MumuControl,
            )

            MumuControl(instance_number=mumu_instance_number)
        else:
            from module.automation.input_handlers.simulator.simulator_control import (
                SimulatorControl,
            )

            # 启动时先清理旧连接
            SimulatorControl.clean_connect()
            SimulatorControl()
    auto.init_input()
    if cfg.simulator:
        if cfg.simulator_type == 0 and IS_WINDOWS:
            from module.automation.input_handlers.simulator.mumu_control import (
                MumuControl,
            )

            MumuControl.connection_device.start_game()
        else:
            from module.automation.input_handlers.simulator.simulator_control import (
                SimulatorControl,
            )

            SimulatorControl.connection_device.start_game()
    else:
        if IS_LINUX:
            # Linux/Proton 的启动链可能在数秒后才出现进程；由
            # screen.init_handle() 统一负责首次启动，避免这里先启动一次、
            # init_handle() 再因暂时看不到进程而重复拉起 Steam。
            if not screen.init_handle():
                raise cannotOperateGameError("Steam 未能打开 Limbus 游戏窗口，请检查 Steam 的启动或停止状态")
            auto.prepare_input()
            if cfg.set_windows:
                screen.set_win()
            return
        game_process.start_game()
        while not screen.init_handle():
            sleep(10)
        if cfg.set_windows:
            screen.set_win()


def _warn_if_game_monitor_hdr_enabled(hooks: TaskHooks | None = None) -> None:
    if not IS_WINDOWS or cfg.simulator or not bool(cfg.get_value("experimental_hdr_warning", True)):
        return

    import win32api
    import win32con

    from module.game_and_screen.hdr import get_monitor_hdr_info

    hwnd = screen.handle.hwnd
    if not hwnd:
        log.warning("游戏窗口句柄无效，跳过 HDR 检测")
        return

    try:
        hmonitor = win32api.MonitorFromWindow(
            hwnd,
            win32con.MONITOR_DEFAULTTONEAREST,
        )
        info = get_monitor_hdr_info(int(hmonitor))
    except Exception as exc:
        log.warning(f"检测游戏显示器 HDR 状态失败: {exc}")
        return

    if info is None or not info.hdr_enabled:
        return

    log.warning("检测到游戏所在显示器已开启 HDR，可能导致图像识别问题")
    active_hooks = hooks or get_task_hooks()
    if active_hooks.on_hdr_warning is not None:
        acknowledged = Event()
        active_hooks.on_hdr_warning(acknowledged)
        acknowledged.wait()


def Resonate_with_Ahab():
    random_number = random.randint(1, 4)
    playsound(f"assets/audio/This_is_all_your_fault_{random_number}.mp3", block=False)


def _get_game_rendering_scale() -> int | None:
    """读取非模拟器模式下 Limbus 的渲染比例设置。"""
    if not IS_WINDOWS:
        return None
    try:
        import json
        import winreg

        root = winreg.HKEY_CURRENT_USER
        sub_key = r"Software\ProjectMoon\LimbusCompany"
        value_name = "LocalSave.LocalGameOptionData_h467498167"
        with winreg.OpenKey(root, sub_key, 0, winreg.KEY_READ) as key:
            raw_data, reg_type = winreg.QueryValueEx(key, value_name)

        if reg_type != winreg.REG_BINARY:
            log.debug(f"游戏设置注册表值类型为 {reg_type}，预期为 REG_BINARY")
            return None

        json_str = raw_data.rstrip(b"\x00").decode("utf-8")
        game_config = json.loads(json_str)
        return game_config.get("_renderingScale")
    except FileNotFoundError:
        log.debug(r"游戏设置注册表路径不存在: HKEY_CURRENT_USER\Software\ProjectMoon\LimbusCompany")
    except PermissionError:
        log.debug("读取游戏设置注册表时权限不足")
    except Exception as e:
        log.debug(f"读取游戏渲染比例失败: {e}")
    return None


def daily_lux_ledger():
    return DailyLuxLedger(cfg.config_path.with_name("daily_lux.sqlite3"))


def Daily_task_wrapper(get_reward=None, *, ledger=None):
    def wrapper():
        active_ledger = ledger if ledger is not None else daily_lux_ledger()
        # Existing battle recovery is recorded at the rewards screen in script_task.
        # The legacy parameter remains compatible for other callers.
        if get_reward in ("EXP", "thread"):
            active_ledger.reconcile_existing(get_reward)
        back_init_menu()
        make_enkephalin_module()
        for kind, target in (("EXP", cfg.set_EXP_count), ("thread", cfg.set_thread_count)):
            label = LUX_LABELS[kind]
            for _ in range(target):
                won, defeated, unverified = active_ledger.tally(kind)
                used = won + defeated + unverified
                if used >= target:
                    break
                result = _run_lux_once(kind, used + 1, target, ledger=active_ledger)
                if result.outcome is not LuxOutcome.VICTORY:
                    raise cannotOperateGameError(f"{label}未确认胜利，保留现场和已预约次数")
                back_init_menu()
                make_enkephalin_module()
            won, defeated, unverified = active_ledger.tally(kind)
            log.info(f"每日{label}：确认胜利 {won}/{target}，失败 {defeated}，未核实 {unverified}（不自动重复）")

    return wrapper


def Buy_enkephalin():
    times = cfg.set_lunacy_to_enkephalin
    back_init_menu()
    if lunacy_to_enkephalin(times=times) is False:
        raise cannotOperateGameError("狂气换体未完成，请查看日志")


def mirror_budget(limit: int | None = None) -> int:
    mir_times = cfg.set_mirror_count
    if cfg.infinite_dungeons:
        mir_times = MAX_MIRROR_ROUNDS
    if cfg.save_rewards and cfg.hard_mirror:
        mir_times = 1
    return min(mir_times, limit) if limit is not None else mir_times


def Mirror_task(hooks: TaskHooks | None = None, *, limit: int | None = None):
    active_hooks = hooks or get_task_hooks()
    mir_times = mirror_budget(limit)
    if cfg.save_rewards and cfg.hard_mirror:
        log.info("启用了保存困牢奖励，将只执行一次困牢，并且不结算")
    finish_times = 0
    log.info(f"AALC_MIRROR_BUDGET_V1 {finish_times} {mir_times}")
    if active_hooks.on_mirror_progress is not None:
        active_hooks.on_mirror_progress(0, mir_times)
    cfg.normalize_and_sync_team_state(persist=False)
    # 开始执行镜牢任务
    while mir_times > 0:
        # Switch before choosing a difficulty-compatible team.
        prepare_auto_hard_mirror()
        # 检测配置的队伍能否顺利执行
        useful = False
        hard = bool(cfg.hard_mirror)
        teams_be_select = cfg.get_value("teams_be_select")
        for index in (i for i, t in enumerate(teams_be_select) if t is True):
            team_setting = cfg.config.teams[f"{index + 1}"]
            if team_setting.fixed_team_use is False:
                useful = True
                break
            if team_setting.fixed_team_use_select == 1 and hard is False:
                useful = True
                break
            if team_setting.fixed_team_use_select == 0 and hard is True:
                useful = True
                break
        if useful is False:
            break

        if not cfg.teams_active_queue:
            break

        team_num = cfg.teams_active_queue[0]
        team_setting = cfg.config.teams[f"{team_num}"]
        # 如果该队伍固定了用途，且用途不符合当前情况，将队首队伍轮转到队尾
        if team_setting.fixed_team_use:
            if (team_setting.fixed_team_use_select == 0 and not cfg.hard_mirror) or (
                team_setting.fixed_team_use_select == 1 and cfg.hard_mirror
            ):
                cfg.rotate_team_queue()
                continue
        # 执行一次镜牢任务，根据执行结果进行处理
        mirror_result = onetime_mir_process(team_setting, team_num)
        if mirror_result:
            mir_times -= 1
            finish_times += 1
            # Commit the completed round before menu navigation, resource
            # refresh or GUI callbacks can fail.
            complete_auto_hard_mirror()
            log.info(f"AALC_MIRROR_BUDGET_V1 {finish_times} {mir_times}")
            cfg.rotate_team_queue()

            # 更新进度条
            if active_hooks.on_mirror_progress is not None:
                active_hooks.on_mirror_progress(finish_times, mir_times)
            msg = f"已完成 {finish_times} 次镜牢"
            log.info(msg)
            back_init_menu()
            if limit is None:
                make_enkephalin_module()
            if limit is None and finish_times == 1 and cfg.re_claim_rewards:  # 完成第一次镜牢后重新领取奖励
                to_get_reward()

    if active_hooks.on_mirror_finished is not None:
        active_hooks.on_mirror_finished()
    if limit is None and cfg.re_claim_rewards and finish_times > 1:
        to_get_reward()


def script_task(
    hooks: TaskHooks | None = None, *, mirror_limit: int | None = None, lux_request: tuple[str, int] | None = None,
) -> None | int:
    active_hooks = hooks or get_task_hooks()
    if mirror_limit is not None and (
        type(mirror_limit) is not int or not 1 <= mirror_limit <= MAX_MIRROR_ROUNDS or not safe_mirror_profile(cfg)
    ):
        raise cannotOperateGameError("镜牢恢复启动已拒绝：局数或当前任务配置无效")
    if lux_request is not None and (
        mirror_limit is not None or lux_request[0] not in LUX_LABELS
        or type(lux_request[1]) is not int or not 1 <= lux_request[1] <= MAX_LUX_RUNS
    ):
        raise cannotOperateGameError("单独刷本请求无效")
    if lux_request is None and safe_mirror_profile(cfg):
        log.info(f"AALC_MIRROR_BUDGET_V1 0 {mirror_budget(mirror_limit)}")
    start_time = time()
    # 获取（启动）游戏对游戏窗口进行设置
    init_game()
    _warn_if_game_monitor_hdr_enabled(active_hooks)

    if cfg.skip_enkephalin:
        log.info("设置了跳过合成脑啡肽，将不会自动合成\nSet to skip make enkephalin, it will not to do")
    if not cfg.simulator:
        if _get_game_rendering_scale() == 2:
            log.warning("当前游戏渲染比例为低, 可能会导致识别错误, 建议设置为中或更高")
        if cfg.set_win_size == 720:
            log.warning("当前游戏分辨率为1280*720, 可能会导致识别错误或卡死, 建议设置为更高分辨率")

    path_manager.initialize_paths()
    auto.clear_img_cache()
    log.debug(f"初始化图片路径: {path_manager.pic_path}")
    retry_monitor.start()

    if mirror_limit is None and lux_request is None and cfg.resonate_with_Ahab:
        Resonate_with_Ahab()

    if lux_request is not None:
        _run_lux_only(*lux_request)
    else:
        # 如果是战斗中，先处理战斗
        ledger = daily_lux_ledger() if cfg.daily_task else None
        if auto.click_element("battle/turn_assets.png", take_screenshot=True):
            if ledger is not None:
                battle.fight(on_lux_reward=ledger.reconcile_existing)
            else:
                battle.fight()

        task_list = []
        # 执行日常刷本任务
        if cfg.daily_task:
            task_list.append(Daily_task_wrapper(ledger=ledger))

        # 执行奖励领取任务
        if cfg.get_reward:
            task_list.append(to_get_reward)

        # 执行狂气换饼任务
        if cfg.buy_enkephalin:
            task_list.append(Buy_enkephalin)

        # 执行镜牢任务
        if cfg.mirror:
            task_list.append(lambda: Mirror_task(hooks=active_hooks, limit=mirror_limit))

        for task in task_list:
            task()

    if cfg.set_reduce_miscontact and not cfg.simulator:
        # 任务已结束，这里只恢复游戏窗口样式，避免把前台重新切回游戏。
        screen.reset_win(activate=False)

    log.info("脚本任务已经完成")
    dt_start = datetime.fromtimestamp(start_time)
    dt_end = datetime.fromtimestamp(time())
    duration = dt_end - dt_start
    secends = duration.total_seconds()
    minutes, seconds = divmod(secends, 60)
    hours, minutes = divmod(minutes, 60)
    run_time = f"{int(hours):02}:{int(minutes):02}:{int(seconds):02}"
    if active_hooks.on_task_completed is not None:
        active_hooks.on_task_completed(run_time)
    if mirror_limit is None and lux_request is None and cfg.resonate_with_Ahab:
        Resonate_with_Ahab()

    should_exit_aalc = False
    if IS_WINDOWS or IS_LINUX:
        # 收尾动作可能主动关闭游戏或模拟器。先停止截图监控，避免设备消失
        # 被误判为断链并触发自动恢复，重新拉起刚关闭的模拟器。
        retry_monitor.stop()
        actions, power_action = get_after_completion_config()
        try:
            should_exit_aalc = execute_after_completion(actions, power_action)
        except Exception:
            log.exception("脚本结束后的操作失败")

    if cfg.simulator:
        if cfg.simulator_type == 0 and IS_WINDOWS:
            from module.automation.input_handlers.simulator.mumu_control import (
                MumuControl,
            )

            MumuControl.clean_connect()

    if should_exit_aalc:
        return 0
    return None

