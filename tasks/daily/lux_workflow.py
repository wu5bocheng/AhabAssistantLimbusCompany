"""Daily and standalone Luxcavation workflow; shared task entry stays in script_task_scheme."""

from module.automation import auto
from module.config import cfg
from module.daily_lux_ledger import DailyLuxLedger
from module.logger import log
from module.lux_run import MIN_THREAD_LEVEL, LuxOutcome, LuxResult
from module.lux_team import mirror_lux_team
from module.my_error.my_error import cannotOperateGameError, unableToFindTeamError
from tasks.base.back_init_menu import back_init_menu
from tasks.base.make_enkephalin_module import make_enkephalin_module
from tasks.battle import battle
from tasks.daily.lux_evidence import CONFIRM, preserve_result
from tasks.daily.luxcavation import EXP_luxcavation, thread_luxcavation
from tasks.teams.team_formation import select_battle_team
from utils.utils import calculate_the_teams, get_day_of_week

LUX_LABELS = {"EXP": "经验本", "thread": "纽本"}


def run_lux_once(kind, index, total, *, ledger=None):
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
        if kind == "thread" and (level is None or level < MIN_THREAD_LEVEL):
            raise cannotOperateGameError(f"纽本等级 {level or '未识别'} 未达到 Lv{MIN_THREAD_LEVEL}，拒绝出战")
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


def run_lux_only(kind, total):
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
        result = run_lux_once(kind, index, total)
        if result.outcome is not LuxOutcome.VICTORY:
            log.warning(f"单独刷{label}中止：确认胜利 {wins}/{total}，第 {index} 次结果为 {result.outcome}")
            raise cannotOperateGameError(f"{label}第 {index} 次未确认获胜，保留现场")
        wins += 1
        if index < total and not back_init_menu(allow_restart=False):
            raise cannotOperateGameError(f"{label}已确认胜利 {wins}/{total}，无法返回主界面续刷")
    log.info(f"单独刷{label}结束：确认胜利 {wins}/{total}")


def daily_lux_ledger():
    return DailyLuxLedger(cfg.config_path.with_name("daily_lux.sqlite3"))


def _prepare_daily_lux_home():
    if not back_init_menu():
        raise cannotOperateGameError("未能返回主界面")
    if make_enkephalin_module() is False:
        log.warning("体力换饼未完成，返回主界面后继续刷本")
        if not back_init_menu(allow_restart=False):
            raise cannotOperateGameError("体力换饼未完成，无法返回主界面")


def Daily_task_wrapper(get_reward=None, *, ledger=None):
    def wrapper():
        active_ledger = ledger if ledger is not None else daily_lux_ledger()
        # Existing battle recovery is recorded at the rewards screen in script_task.
        # The legacy parameter remains compatible for other callers.
        if get_reward in ("EXP", "thread"):
            active_ledger.reconcile_existing(get_reward)
        _prepare_daily_lux_home()
        for kind, target in (("EXP", cfg.set_EXP_count), ("thread", cfg.set_thread_count)):
            label = LUX_LABELS[kind]
            for _ in range(target):
                won, defeated, unverified = active_ledger.tally(kind)
                used = won + defeated + unverified
                if used >= target:
                    break
                result = run_lux_once(kind, used + 1, target, ledger=active_ledger)
                if result.outcome is not LuxOutcome.VICTORY:
                    raise cannotOperateGameError(f"{label}未确认胜利，保留现场和已预约次数")
                _prepare_daily_lux_home()
            won, defeated, unverified = active_ledger.tally(kind)
            log.info(f"每日{label}：确认胜利 {won}/{target}，失败 {defeated}，未核实 {unverified}（不自动重复）")

    return wrapper

