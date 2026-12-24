from time import sleep

from PIL import ImageChops

from module.automation import auto
from module.config import cfg
from module.logger import log
from module.lux_run import read_lux_level
from module.my_error.my_error import cannotOperateGameError
from module.ocr import ocr


def _prepare_continuous_combat_count(
    combat_count: int,
    log_prefix: str,
    box_position: tuple[int, int] | None = None,
) -> bool:
    if box_position is not None:
        auto.mouse_click(box_position[0], box_position[1])
    else:
        pos = auto.find_element("luxcavation/thread_continuous_combat_show_box.png", threshold=0.85)
        if not pos:
            log.debug(f"{log_prefix}未找到连续战斗设置入口")
            return False
        auto.mouse_click(pos[0], pos[1])

    up_button = None
    for attempt in range(2):
        sleep(0.4 if attempt == 0 else 0.2)
        up_button = auto.find_element(
            "luxcavation/continuous_combat_up_box.png",
            threshold=0.85,
            take_screenshot=True
        )
        if up_button:
            break

    if not up_button:
        log.debug(f"{log_prefix}未找到连续战斗增加按钮")
        return False

    for _ in range(combat_count - 1):
        auto.mouse_click(up_button[0], up_button[1])
        sleep(0.1)

    log.debug(f"{log_prefix}连续战斗次数已设置为 {combat_count} 次")
    return True


# Compare card artwork, not entry-button coordinates: cards can occupy the
# exact same positions after a horizontal page change.
_EXP_MAX_SWIPES = 16
_EXP_EDGE_CONFIRMATIONS = 2


def _exp_card_signature(image, entry_y):
    width, height = image.size
    top = max(0, int(entry_y - 0.40 * height))
    bottom = min(height, int(entry_y - 0.08 * height))
    return image.convert("L").crop(
        (int(width * 0.16), top, int(width * 0.84), bottom)
    ).resize((96, 32))


def _exp_same_view(previous, current):
    histogram = ImageChops.difference(previous, current).histogram()
    count = sum(histogram)
    mean = sum(value * n for value, n in enumerate(histogram)) / count
    changed = sum(histogram[13:]) / count
    return mean <= 2.5 and changed <= 0.025


def _exp_scroll_to_highest(initial_entries):
    """Find the right edge, then find the first available stage if locked."""
    entry_y = int(sorted(y for _, y in initial_entries)[len(initial_entries) // 2])
    image = auto.screenshot
    width, height = image.size
    # Drag across card artwork, not the Start button or the top navigation.
    drag_y = max(int(height * 0.18), int(entry_y - height * 0.22))

    def read_view():
        auto.mouse_to_blank()
        sleep(0.45)
        image = auto.take_screenshot()
        if image is None:
            raise cannotOperateGameError("经验本滑动后截图失败，取消选关")
        return _exp_card_signature(image, entry_y)

    def entries():
        matches = auto.find_element(
            "luxcavation/exp_enter.png", threshold=0.85,
            find_type="image_with_multiple_targets",
        )
        return sorted(matches or [], key=lambda point: point[0], reverse=True)

    previous = read_view()
    stable = 0
    for _ in range(_EXP_MAX_SWIPES):
        # Swipe left to reveal later (rightward) pages.
        auto.mouse_drag(int(width * 0.78), drag_y, drag_time=0.45,
                        dx=-int(width * 0.53), move_back=False)
        current = read_view()
        stable = stable + 1 if _exp_same_view(previous, current) else 0
        previous = current
        if stable >= _EXP_EDGE_CONFIRMATIONS:
            log.debug("经验本已到达最右端")
            break
    else:
        raise cannotOperateGameError("经验本未能确认列表最右端，取消选关")

    level = entries()
    if level:
        return level

    # Future locked stages can occupy the entire last page. Backtrack in
    # overlapping small steps so an unlocked stage cannot be skipped.
    stable = 0
    for _ in range(_EXP_MAX_SWIPES):
        auto.mouse_drag(int(width * 0.29), drag_y, drag_time=0.45,
                        dx=int(width * 0.24), move_back=False)
        current = read_view()
        level = entries()
        if level:
            log.debug("经验本右端关卡未解锁，已回退到最高可用关卡")
            return level
        stable = stable + 1 if _exp_same_view(previous, current) else 0
        previous = current
        if stable >= _EXP_EDGE_CONFIRMATIONS:
            break
    raise cannotOperateGameError("经验本找不到已解锁关卡，取消选关")


def _selected_level(kind, position):
    """Read the level on the selected card/row, before clicking it."""
    x, y = position
    w, h = auto.screenshot.size
    if kind == "EXP":
        bounds = (x - 0.06 * w, y - 0.21 * h, x + 0.15 * w, y - 0.075 * h)
    else:
        bounds = (x - 0.28 * w, y - 0.081 * h, x - 0.10 * w, y - 0.024 * h)
    x0, y0, x1, y1 = bounds
    area = (max(0, int(x0)), max(0, int(y0)), min(w, int(x1)), min(h, int(y1)))
    try:
        crop = auto.screenshot.crop(area)
        result = ocr.run(crop.resize((2 * crop.width, 2 * crop.height)))
        return read_lux_level(result.txts or [])
    except Exception:
        log.debug("无法读取刷本关卡等级", exc_info=True)
        return None


def EXP_luxcavation(combat_count: int = 1):
    loop_count = 30
    auto.model = "clam"
    for _ in range(60):
        # 自动截图
        if auto.take_screenshot() is None:
            continue
        if auto.find_element("teams/identify_assets.png"):
            return None
        if (
            auto.find_element("home/first_prompt_assets.png", model="clam")
            and (
                auto.find_element("home/back_assets.png", model="normal")
                or auto.find_element("home/back2_assets.png", model="normal")
            )
            and not auto.find_element("luxcavation/exp_enter.png", threshold=0.85)
        ):
            auto.key_press("esc")
            continue
        if auto.find_element("luxcavation/exp_enter.png", threshold=0.85, take_screenshot=True):
            if level := auto.find_element("luxcavation/exp_enter.png", find_type="image_with_multiple_targets"):
                level = _exp_scroll_to_highest(level)
                scale = cfg.set_win_size / 1440
                log.debug(f"经验本检测到 {len(level)} 个关卡入口: {level}")
                for lv_idx, lv in enumerate(level):
                    stage_level = _selected_level("EXP", lv)
                    if combat_count > 1:
                        box_position = (lv[0] + 300 * scale, lv[1] - 450 * scale)
                        if not _prepare_continuous_combat_count(combat_count, "EXP", box_position):
                            log.debug(f"经验本第 {lv_idx + 1} 关连续战斗设置失败，降级尝试下一关")
                            continue

                    for retry in range(3):
                        log.debug(f"经验本尝试入口 {lv_idx + 1}（等级 {stage_level or '未识别'}），第 {retry + 1}/3 次")
                        auto.mouse_click(lv[0], lv[1])
                        sleep(1)
                        auto.mouse_to_blank()
                        for _ in range(3):
                            if auto.find_element("teams/identify_assets.png", model="clam", take_screenshot=True):
                                return stage_level
                    log.debug(f"经验本入口 {lv_idx + 1} 未进入编队，继续查找")
        if auto.click_element("home/luxcavation_assets.png"):
            continue
        if auto.find_element("home/inferno_bus_assets.png") and not auto.find_element("home/luxcavation_assets.png"):
            sleep(1)
            if not auto.find_element("home/luxcavation_assets.png"):
                auto.click_element("home/window_assets.png")
                continue
        if auto.find_element("base/renew_confirm_assets.png", model="clam") and auto.find_element(
            "home/drive_assets.png", model="normal"
        ):
            auto.click_element("base/renew_confirm_assets.png")
            from tasks.base.back_init_menu import back_init_menu

            back_init_menu()
            continue
        if auto.click_element("home/drive_assets.png"):
            sleep(0.5)
            continue
        auto.mouse_to_blank()

        loop_count -= 1
        if loop_count < 20:
            auto.model = "normal"
        if loop_count < 10:
            auto.model = "aggressive"
        if loop_count < 0:
            raise cannotOperateGameError("无法进入经验本，取消本次任务")
    else:
        raise cannotOperateGameError("经验本导航重试超限，取消本次任务")


def _thread_stage_entries():
    width, height = auto.screenshot.size
    area = (width // 2, int(0.15 * height), int(0.94 * width), int(0.85 * height))
    entries = auto.find_element(
        "luxcavation/thread_consume.png", threshold=0.87,
        find_type="image_with_multiple_targets", my_crop=area, min_dist=30,
    )
    return sorted(entries or [], key=lambda point: point[1], reverse=True)


def _choose_thread_stage(entries):
    width, height = auto.screenshot.size
    if scroll_bar := auto.find_element("luxcavation/thread_scroll_bar.png"):
        auto.mouse_drag_down(*scroll_bar, reverse=2)
    else:
        x, y = entries[0]
        auto.mouse_drag(x, y, drag_time=0.45, dy=-int(height * 0.38), move_back=False)
    for _ in range(10):
        auto.mouse_to_blank()
        if auto.take_screenshot() is not None and (entries := _thread_stage_entries()):
            break
        # The last page can be entirely locked, so backtrack in overlapping steps.
        auto.mouse_drag(int(width * 0.57), int(height * 0.48), drag_time=0.45,
                        dy=int(height * 0.14), move_back=False)
    else:
        raise cannotOperateGameError("纽本关卡列表没有识别到可用入口")

    for x, y in entries:
        stage_level = _selected_level("thread", (x, y))
        log.debug(f"纽本尝试关卡：等级 {stage_level or '未识别'}")
        # The cost icon anchors the row; Enter is centered above it.
        auto.mouse_click(x + round(width * 0.008), y - round(height * 0.05))
        sleep(0.3)
        auto.mouse_to_blank()
        for _ in range(4):
            if auto.find_element("teams/identify_assets.png", model="clam", take_screenshot=True):
                return stage_level
        if not _thread_stage_entries():
            raise cannotOperateGameError("纽本点击后未验证编队界面")
    raise cannotOperateGameError("纽本关卡入口未能进入编队")


def thread_luxcavation(combat_count: int = 1):
    loop_count = 30
    enter_attempts = 0
    continuous_combat_set = False
    auto.model = "clam"
    for _ in range(60):
        if auto.take_screenshot() is None:
            continue
        if auto.find_element("teams/identify_assets.png", model="clam"):
            return None
        if auto.find_element("luxcavation/thread_scroll_bar.png", model="clam"):
            if entries := _thread_stage_entries():
                return _choose_thread_stage(entries)
        if auto.find_element("luxcavation/thread_enter_up80_assets.png", model="clam"):
            # The door icon is the Enter button. The reward icon above it is
            # only an anchor; clicking an estimate can miss the button.
            enter = auto.find_element("luxcavation/thread_enter_assets.png", threshold=0.87, model="clam")
            if not enter or enter_attempts >= 3:
                raise cannotOperateGameError("纽本未能确认 Enter 或关卡列表，已停止重试")
            if combat_count > 1 and not continuous_combat_set:
                if not _prepare_continuous_combat_count(combat_count, "Thread"):
                    raise cannotOperateGameError("纽本连续战斗设置失败")
                continuous_combat_set = True
            enter_attempts += 1
            log.debug(f"纽本点击 Enter，第 {enter_attempts}/3 次")
            # Aim inside the button label, rather than at the tiny icon on its edge.
            auto.mouse_click(enter[0] + round(auto.screenshot.width * 0.023), enter[1])
            sleep(0.3)
            auto.mouse_to_blank()
            for _ in range(3):
                if auto.take_screenshot() is not None and (entries := _thread_stage_entries()):
                    return _choose_thread_stage(entries)
            continue
        if auto.click_element("luxcavation/thread_assets.png"):
            sleep(0.5)
            continue
        if (
            auto.find_element("home/first_prompt_assets.png", model="clam")
            and (
                auto.find_element("home/back_assets.png", model="normal")
                or auto.find_element("home/back2_assets.png", model="normal")
            )
        ):
            auto.key_press("esc")
            continue
        if auto.click_element("home/luxcavation_assets.png"):
            continue
        if auto.find_element("home/inferno_bus_assets.png") and not auto.find_element("home/luxcavation_assets.png"):
            sleep(1)
            if not auto.find_element("home/luxcavation_assets.png"):
                auto.click_element("home/window_assets.png")
                continue
        if auto.find_element("base/renew_confirm_assets.png", model="clam") and auto.find_element(
            "home/drive_assets.png", model="normal"
        ):
            auto.click_element("base/renew_confirm_assets.png")
            from tasks.base.back_init_menu import back_init_menu

            back_init_menu()
            continue
        if auto.click_element("home/drive_assets.png"):
            sleep(0.5)
            continue
        auto.mouse_to_blank()
        loop_count -= 1
        if loop_count < 20:
            auto.model = "normal"
        if loop_count < 10:
            auto.model = "aggressive"
        if loop_count < 0:
            raise cannotOperateGameError("无法进入纽本，取消本次任务")
    raise cannotOperateGameError("纽本导航重试超限，取消本次任务")
