from time import sleep

from module.automation import auto
from module.config import cfg
from module.logger import log
from module.lux_run import MIN_THREAD_LEVEL, read_lux_level
from module.my_error.my_error import cannotOperateGameError
from module.ocr import ocr
from tasks.base.attendance import dismiss_attendance_popup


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
            if level := auto.find_element(
                "luxcavation/exp_enter.png", threshold=0.85, find_type="image_with_multiple_targets"
            ):
                # The default page already shows the highest unlocked stage at the right.
                level = sorted(level, key=lambda point: point[0], reverse=True)
                scale = cfg.set_win_size / 1440
                log.debug(f"经验本默认页检测到 {len(level)} 个关卡入口（从右到左）: {level}")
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
        if auto.find_element("home/drive_assets.png"):
            if dismiss_attendance_popup():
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


def _thread_ocr_entries():
    """Locate difficulty/Enter pairs independently of the reward icon artwork."""
    w, h = auto.screenshot.size
    x0, y0, x1, y1 = (round(w * 0.32), round(h * 0.32), round(w * 0.684), round(h * 0.736))
    try:
        crop = auto.screenshot.crop((x0, y0, x1, y1))
        result = ocr.run(crop.resize((crop.width * 2, crop.height * 2)))
        if result.boxes is None or result.scores is None:
            return []
        difficulties, buttons = [], []
        for txt, box, score in zip(result.txts or [], result.boxes, result.scores):
            if score < 0.85:
                continue
            x = x0 + sum(float(p[0]) for p in box) / (2 * len(box))
            y = y0 + sum(float(p[1]) for p in box) / (2 * len(box))
            if x < w * 0.55 and read_lux_level([txt]) is not None:
                difficulties.append(y)
            elif x > w * 0.59 and txt.strip().casefold() in ("enter", "进入", "進入"):
                buttons.append((x, y))
        # Use only an unambiguous button on the same row. Express its center
        # in the existing cost-anchor coordinate system so level verification
        # and the click use precisely the same row in both detection methods.
        return [
            (round(x - w * 0.008), round(y + h * 0.05))
            for x, y in buttons
            if sum(abs(y - level_y) <= h * 0.025 for level_y in difficulties) == 1
        ]
    except Exception:
        log.debug("纽本关卡文字识别失败", exc_info=True)
        return []


def _thread_stage_entries():
    width, height = auto.screenshot.size
    area = (width // 2, int(0.15 * height), int(0.94 * width), int(0.85 * height))
    entries = auto.find_element(
        "luxcavation/thread_consume.png", threshold=0.87,
        find_type="image_with_multiple_targets", my_crop=area, min_dist=30,
    )
    entries = list(entries or [])
    # Prefer the actual Enter label where OCR confirms it. A new boss/reward
    # can have a different cost icon; never silently omit that row.
    for point in _thread_ocr_entries():
        entries = [old for old in entries if abs(old[1] - point[1]) > height * 0.025]
        entries.append(point)
    return sorted(entries, key=lambda point: point[1], reverse=True)


def _thread_stage_list_open():
    # The scrollbar template also matches decorations elsewhere on the outer page.
    w, h = auto.screenshot.size
    return auto.find_element(
        "luxcavation/thread_scroll_bar.png", model="clam",
        my_crop=(round(0.67 * w), round(0.25 * h), round(0.73 * w), round(0.78 * h)),
    )


def _choose_thread_stage(entries):
    # A failed click is not a reason to spend a reward on a lower stage.
    # Require two fresh frames of the highest row, not just a cost icon.
    log.debug(f"纽本默认页检测到 {len(entries)} 个关卡入口（从下到上）: {entries}")
    highest_seen = MIN_THREAD_LEVEL
    clicked_level = None
    for attempt in range(3):
        previous = None
        for _ in range(6):
            if auto.take_screenshot() is None:
                previous = None
                continue
            if auto.find_element("teams/identify_assets.png", model="clam"):
                if clicked_level is not None:
                    return clicked_level
                raise cannotOperateGameError("纽本编队界面没有已核实的关卡等级")
            entries = _thread_stage_entries()
            if entries:
                # The freshly opened list displays the highest unlocked row at the bottom.
                readings = [(point, _selected_level("thread", point)) for point in entries]
                highest_seen = max(highest_seen, *(level or 0 for _, level in readings))
                (x, y), stage_level = readings[0]
                log.debug(f"纽本等级校验：{readings}，最低允许 {highest_seen}")
                if stage_level == highest_seen:
                    if previous and previous[2] == stage_level and abs(previous[0] - x) <= 8 and abs(previous[1] - y) <= 8:
                        break
                    previous = (x, y, stage_level)
                else:
                    previous = None
            else:
                previous = None
            sleep(0.25)
        else:
            raise cannotOperateGameError(f"未连续确认最高纽本等级（至少 Lv{highest_seen}），拒绝降级")

        width, height = auto.screenshot.size
        log.debug(f"纽本已核实最高关卡 Lv{stage_level}，第 {attempt + 1}/3 次尝试")
        # The cost icon anchors the row; Enter is centered above it.
        auto.mouse_click(x + round(width * 0.008), y - round(height * 0.05))
        clicked_level = stage_level
        sleep(0.3)
        auto.mouse_to_blank()
        for _ in range(6):
            if auto.take_screenshot() is not None and auto.find_element("teams/identify_assets.png", model="clam"):
                return stage_level
            sleep(0.4)
    raise cannotOperateGameError("最高等级纽本入口未能进入编队，拒绝降级")


def thread_luxcavation(combat_count: int = 1):
    loop_count = 30
    enter_attempts = 0
    continuous_combat_set = False
    auto.model = "clam"
    for _ in range(60):
        if auto.take_screenshot() is None:
            continue
        if auto.find_element("teams/identify_assets.png", model="clam"):
            raise cannotOperateGameError("纽本编队界面没有已核实的关卡等级")
        if auto.find_element("luxcavation/thread_enter_up80_assets.png", model="clam"):
            if enter_attempts >= 3:
                raise cannotOperateGameError("纽本未能确认 Enter 或关卡列表，已停止重试")
            enter_attempts += 1
            # The door icon is the Enter button. The reward icon above it is
            # only an anchor; clicking an estimate can miss the button.
            enter = auto.find_element("luxcavation/thread_enter_assets.png", threshold=0.87, model="clam")
            if not enter:
                log.debug(f"纽本未确认 Enter 位置，第 {enter_attempts}/3 次")
                continue
            if combat_count > 1 and not continuous_combat_set:
                if not _prepare_continuous_combat_count(combat_count, "Thread"):
                    raise cannotOperateGameError("纽本连续战斗设置失败")
                continuous_combat_set = True
            log.debug(f"纽本点击 Enter，第 {enter_attempts}/3 次")
            # Aim inside the button label, rather than at the tiny icon on its edge.
            auto.mouse_click(enter[0] + round(auto.screenshot.width * 0.023), enter[1])
            sleep(0.3)
            auto.mouse_to_blank()
            sleep(0.2)
            for _ in range(3):
                if auto.take_screenshot() is not None and (entries := _thread_stage_entries()):
                    return _choose_thread_stage(entries)
            continue
        if _thread_stage_list_open() and (entries := _thread_stage_entries()):
            return _choose_thread_stage(entries)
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
        if auto.find_element("home/drive_assets.png"):
            if dismiss_attendance_popup():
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

