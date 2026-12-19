from time import monotonic, sleep

from module.automation import TextMatchResult, auto
from module.config import cfg, theme_list
from module.decorator.decorator import begin_and_finish_time_log
from module.logger import log
from module.my_error.my_error import cannotOperateGameError
from utils.path_manager import path_manager

_PACK_MARKER = "mirror/theme_pack/feature_theme_pack_assets.png"
_PACK_FEATURES = "mirror/theme_pack/theme_pack_features.png"


def _same_pack(packs, target):
    tolerance = 30 * cfg.set_win_size / 1080
    return next(
        (p for p in packs if abs(p[0] - target[0]) <= tolerance and abs(p[1] - target[1]) <= tolerance),
        None,
    )


def _wait_for_pack_result(pack, timeout, interval):
    """Return success, or a verified position if the same pack is still selectable."""
    deadline = monotonic() + timeout
    confirmed_frames = 0
    selectable_frames = 0
    still_visible = None
    while monotonic() < deadline:
        screenshot = auto.take_screenshot(interval=interval)
        if screenshot is None:
            confirmed_frames = 0
            selectable_frames = 0
            still_visible = None
        else:
            packs = auto.find_element(_PACK_FEATURES, find_type="image_with_multiple_targets") or []
            marker = auto.find_element(_PACK_MARKER)
            still_visible = _same_pack(packs, pack) if marker else None
            selectable_frames = selectable_frames + 1 if still_visible is not None else 0
            selected = (
                not packs
                and not marker
                and (
                    auto.find_element("mirror/road_in_mir/legend_assets.png")
                    or auto.find_element("mirror/road_in_mir/event_effect_button.png", threshold=0.75)
                    or auto.find_element("mirror/road_in_mir/select_encounter_reward_card_assets.png")
                )
            )
            confirmed_frames = confirmed_frames + 1 if selected else 0
            if confirmed_frames >= 3:
                return True, None
        sleep(min(interval, max(0, deadline - monotonic())))
    return False, still_visible if selectable_frames >= 2 else None


def _drag_select_pack(pack, *, timeout: float = 6.0, interval: float = 0.45) -> bool:
    for attempt in range(2):
        if auto.mouse_drag_for_selection(*pack, retry=bool(attempt)) is False:
            log.debug("未能完整发送主题包拖拽，检查游戏画面")
        selected, remaining = _wait_for_pack_result(pack, timeout, interval)
        if selected:
            return True
        if attempt or remaining is None:
            break
        # Take a new frame before retrying. Never drag into an unknown transition.
        if auto.take_screenshot(interval=interval) is None or not auto.find_element(_PACK_MARKER):
            break
        packs = auto.find_element(_PACK_FEATURES, find_type="image_with_multiple_targets") or []
        if (pack := _same_pack(packs, remaining)) is None:
            break
        log.info("原主题包仍在选包页，重新定位后再拖拽一次")
    return False


def _select_or_stop(pack):
    if not _drag_select_pack(pack):
        raise cannotOperateGameError("未能确认镜牢主题包选择。请手动选包后继续，当前镜牢未被退出。")


def get_theme_pack_difficulty():
    if auto.find_element("mirror/theme_pack/normal_assets.png", take_screenshot=True):
        return "normal"
    if auto.find_element("mirror/theme_pack/hard_assets.png"):
        return "hard"


def switch_theme_pack_difficulty(hard_mode=False):
    target = "hard" if hard_mode else "normal"
    current = get_theme_pack_difficulty()
    if current is None:
        log.info("无法确认当前镜牢主题包难度，继续选择主题包")
        return
    if current == target:
        return
    if not auto.click_element(f"mirror/theme_pack/{current}_assets.png"):
        log.info("无法确认当前镜牢主题包难度，继续选择主题包")
        return
    sleep(2)  # 等待难度切换动画结束及主题包重新加载
    switched = get_theme_pack_difficulty()
    log.info(f"镜牢主题包难度切换{'成功' if switched == target else '失败'}: {current} -> {switched}")


@begin_and_finish_time_log(task_name="选择镜牢主题包")
# 选择镜牢主题包
def select_theme_pack(hard_mode=False, floor=None, team_num=None, use_custom_theme_pack_weight=False):
    auto.model = "clam"
    scale = cfg.set_win_size / 1080
    if path_manager.current_language == "zh_cn":
        theme_pack_list_zh = theme_list.get_effective_theme_pack_list(
            hard_mode, "zh_cn", team_num, use_custom_theme_pack_weight
        )
        theme_pack_list_en = {}
    elif path_manager.current_language == "en":
        theme_pack_list_zh = {}
        theme_pack_list_en = theme_list.get_effective_theme_pack_list(
            hard_mode, "en", team_num, use_custom_theme_pack_weight
        )
    else:
        theme_pack_list_zh = theme_list.get_effective_theme_pack_list(
            hard_mode, "zh_cn", team_num, use_custom_theme_pack_weight
        )
        theme_pack_list_en = theme_list.get_effective_theme_pack_list(
            hard_mode, "en", team_num, use_custom_theme_pack_weight
        )
    # 游戏更新后新增的主题包尚未收录时的兜底权重，取自「未知 / unknown」配置项
    unknown_weight = int(theme_pack_list_zh.get("未知", theme_pack_list_en.get("unknown", -5)))
    refresh_times = 3
    for loop_count in range(30, -1, -1):
        # 自动截图
        if auto.take_screenshot() is None:
            sleep(0.3)
            continue

        if auto.find_element("mirror/road_in_mir/legend_assets.png") and not auto.find_element(_PACK_MARKER):
            return
        if loop_count < 10:
            auto.model = "aggressive"
        elif loop_count < 20:
            auto.model = "normal"

        try:
            if floor == 5 and cfg.select_event_pack:
                if all_theme_pack := auto.find_element(
                    _PACK_FEATURES,
                    find_type="image_with_multiple_targets",
                ):
                    all_theme_pack.sort(key=lambda pos: (pos[0], pos[1]))
                    log.debug(f"选择卡包: {all_theme_pack[0]}")
                    _select_or_stop(all_theme_pack[0])
                    msg = "此次主题包选择了最左边的（活动）卡包"
                    log.info(msg)
                    return
            weight_list = []
            pack_name = []
            if all_theme_pack := auto.find_element(
                _PACK_FEATURES,
                find_type="image_with_multiple_targets",
            ):
                if floor == 5 and cfg.skip_event_pack:
                    all_theme_pack.sort(key=lambda pos: (pos[0], pos[1]))
                    all_theme_pack.pop(0)  # 删除最左边的卡包
                if not all_theme_pack:
                    continue
                for pack in all_theme_pack:
                    top_left = (
                        max(pack[0] - 210 * scale, 0),
                        max(pack[1] - 60 * scale, 0),
                    )
                    bottom_right = (
                        min(pack[0] + 60 * scale, cfg.set_win_size * 16 / 9),
                        min(pack[1] + 390 * scale, cfg.set_win_size),
                    )
                    crop = (top_left[0], top_left[1], bottom_right[0], bottom_right[1])
                    result = auto.find_language_text(theme_pack_list_zh, theme_pack_list_en, crop)
                    if isinstance(result, TextMatchResult):
                        theme_pack_weight = result.value
                        theme_pack_name = result.text
                    else:
                        theme_pack_weight = unknown_weight
                        theme_pack_name = "unknown"

                    weight_list.append(theme_pack_weight)  # 采用最大值的形式，权重越大，优先级越高
                    pack_name.append(theme_pack_name)

                # 选择权重最大的主题包
                max_weight = max(weight_list)
                log.debug(f"当前主题包权重列表：{list(zip(pack_name, weight_list))}")
                # 如果存在权重最大值大于等于优选阈值的主题包，则选择该主题包
                if max_weight >= int(theme_list.preferred_thresholds) or refresh_times <= 0:
                    max_index = weight_list.index(max_weight)
                    pack = all_theme_pack[max_index]
                    log.debug(f"选择卡包: {pack}")
                    _select_or_stop(pack)
                    msg = f"此次选择卡包关键词：{pack_name[max_index]}"
                    log.info(msg)
                    return

        except cannotOperateGameError:
            raise
        except Exception as e:
            log.error(f"识别主题包出错:{e}")
            continue

        if refresh_times > 0 and auto.click_element("mirror/theme_pack/refresh_assets.png"):
            refresh_times -= 1
            auto.mouse_to_blank()
            sleep(1)
            continue
        if refresh_times > 0 and loop_count < 15:
            auto.mouse_to_blank(move_back=False)
    raise cannotOperateGameError("未能识别可选的镜牢主题包。请检查当前选包页后继续。")
