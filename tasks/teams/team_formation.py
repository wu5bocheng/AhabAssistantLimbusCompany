import re
from math import ceil
from time import sleep

from module.automation import auto
from module.config import cfg
from module.decorator.decorator import begin_and_finish_time_log
from module.logger import log
from module.lux_team import read_participant_count
from module.platform_compat import IS_WINDOWS
from tasks import all_sinners_name_zh

from .team_list import SteamTeamList

WINDOWS_ORDERED_TEAM_PAGE_SWIPE_DISTANCE = 400
NAMED_TEAM_PAGE_SWIPE_DISTANCE = 385
TEAM_LIST_RESET_BOTTOM_MARGIN = 60
ORDERED_TEAM_PAGE_SIZE = 5
ORDERED_TEAM_COUNT = 40
ORDERED_TEAM_VISIBLE_ROWS = 6
ORDERED_TEAM_ROW_HEIGHT = 72.5
SIMULATOR_ORDERED_TEAM_PAGE_SWIPE_DISTANCE = 375
ORDERED_TEAM_LAST_PAGE_INDEX = (ORDERED_TEAM_COUNT - 1) // ORDERED_TEAM_PAGE_SIZE
ORDERED_TEAM_LAST_PAGE_START = ORDERED_TEAM_COUNT - ORDERED_TEAM_VISIBLE_ROWS + 1
ORDERED_TEAM_BOTTOM_PAGE_OFFSET = ORDERED_TEAM_ROW_HEIGHT / 2
ORDERED_TEAM_PAGE_SWIPE_DISTANCE = ORDERED_TEAM_ROW_HEIGHT * ORDERED_TEAM_PAGE_SIZE
ORDERED_TEAM_LAST_PAGE_SWIPE_DISTANCE = (
    (
        ORDERED_TEAM_LAST_PAGE_START
        - 1
        - (ORDERED_TEAM_LAST_PAGE_INDEX - 1) * ORDERED_TEAM_PAGE_SIZE
    )
    * ORDERED_TEAM_ROW_HEIGHT
    - ORDERED_TEAM_BOTTOM_PAGE_OFFSET
)


# 清队
def clean_team():
    scale = cfg.set_win_size / 1440
    while True:
        # 自动截图
        if auto.take_screenshot() is None:
            continue
        if auto.click_element("teams/clear_selection_confirm_assets.png"):
            break
        if (identify_position := auto.find_element("teams/identify_assets.png")) and auto.mouse_action_with_pos(
            [identify_position[0], identify_position[1] + 600 * scale]
        ):
            sleep(0.5)
            auto.take_screenshot()
            if auto.find_element("teams/clear_selection_confirm_assets.png") is None:
                break


@begin_and_finish_time_log(task_name="罪人编队")
# 编队
def team_formation(sinner_team):
    scale = cfg.set_win_size / 1440

    clean_team()
    while auto.take_screenshot() is None:
        continue
    if reset_team := auto.find_element("teams/identify_assets.png"):
        positions = _roster_grid(reset_team, scale)
    else:
        log.error("无法找到罪人编队的起始位置")
        return
    sleep(0.5)

    for i in range(1, 13):
        if i in sinner_team:
            sinner = sinner_team.index(i)
        else:
            return
        auto.mouse_click(*positions[sinner])
        sleep(cfg.mouse_action_interval)


def _roster_grid(anchor, scale):
    x, y = anchor
    return tuple(
        (x + (270 * column - 1800) * scale, y + (130 + 500 * row) * scale)
        for row in range(2)
        for column in range(6)
    )


def _selected_roster_slots(positions, scale):
    x0, y0 = positions[0]
    x1, y1 = positions[-1]
    badges = auto.find_element(
        "teams/selected.png", find_type="image_with_multiple_targets", threshold=0.85,
        my_crop=(int(x0 - 150 * scale), int(y0 - 155 * scale),
                 int(x1 + 150 * scale), int(y1 + 155 * scale)),
        min_dist=max(10, round(110 * scale)),
    )
    selected = set()
    for x, y in badges or []:
        candidates = [
            index for index, (px, py) in enumerate(positions, start=1)
            if abs(x - px) <= 95 * scale and abs(y - py) <= 150 * scale
        ]
        if len(candidates) != 1 or candidates[0] in selected:
            return None
        selected.add(candidates[0])
    return selected


def _apply_mirror_roster(roster, counts, read_counts, scale):
    selected, limit = counts
    desired = roster[:limit]
    if not desired:
        return False
    anchor = auto.find_element("teams/identify_assets.png", model="clam")
    if not anchor:
        return False
    positions = _roster_grid(anchor, scale)

    def verify(expected):
        # Hovering a portrait can cover its selected badge with a tooltip.
        auto.mouse_to_blank()
        empty_frames = 0
        for _ in range(3):
            frame = auto.take_screenshot()
            if frame is None:
                empty_frames = 0
                continue
            observed = read_counts(frame)
            slots = _selected_roster_slots(positions, scale)
            if observed == (len(expected), limit) and slots == expected:
                return True
            # An empty roster dims the zero. Accept missing OCR only when all
            # three fresh team frames show no selected badges or conflicting count.
            if not expected and observed is None and slots == expected and auto.find_element(
                "teams/identify_assets.png", model="clam"
            ):
                empty_frames += 1
            else:
                empty_frames = 0
            log.debug(f"刷本编队校验：预期 {sorted(expected)}，人数 {observed}，选中 {slots}")
        return empty_frames == 3

    previous = _selected_roster_slots(positions, scale)
    if previous is None or len(previous) != selected:
        log.warning("刷本编队：当前已选头像与人数不一致，取消开战")
        return False
    if previous:
        clean_team()
    if not verify(set()):
        log.warning("刷本编队：未验证清空出战名单，取消开战")
        return False

    # The game gives each newly selected portrait the next deployment number.
    # Starting at zero and checking each addition verifies both membership and order.
    expected = set()
    for slot in desired:
        following = expected | {slot}
        for attempt in range(2):
            if auto.mouse_click(*positions[slot - 1]) is False:
                return False
            # Let the game receive the click before moving the cursor off the card.
            sleep(max(0.3, cfg.mouse_action_interval))
            if verify(following):
                expected = following
                break
            if attempt == 0 and verify(expected):
                continue  # It is safe to retry only when the roster did not change.
            log.warning(f"刷本编队：第 {len(following)} 位未验证为 {all_sinners_name_zh[slot - 1]}，取消开战")
            return False
    names = " → ".join(all_sinners_name_zh[slot - 1] for slot in desired)
    log.info(f"刷本编队：已核对镜牢出战顺序 {names}（{len(desired)}/{limit}，配置 {len(roster)} 人）")
    return True


def _ordered_team_page_swipe_distance(page_index=None):
    if not cfg.simulator:
        return WINDOWS_ORDERED_TEAM_PAGE_SWIPE_DISTANCE
    if getattr(cfg, "simulator_type", 10) == 0:
        if page_index == ORDERED_TEAM_LAST_PAGE_INDEX:
            return ORDERED_TEAM_LAST_PAGE_SWIPE_DISTANCE
        return ORDERED_TEAM_PAGE_SWIPE_DISTANCE
    return SIMULATOR_ORDERED_TEAM_PAGE_SWIPE_DISTANCE


def _team_list_reset_swipe_distance(start_y, window_height, scale):
    """Return a downward reset distance whose endpoint stays inside the client."""
    return max(0, window_height - start_y - TEAM_LIST_RESET_BOTTOM_MARGIN * scale)


def _team_list_reset_swipe_count(reset_distance, scale):
    """Return enough reset swipes to cover all 40 rows from the bottom."""
    scroll_extent = (
        (ORDERED_TEAM_LAST_PAGE_START - 1) * ORDERED_TEAM_ROW_HEIGHT
        - ORDERED_TEAM_BOTTOM_PAGE_OFFSET
    ) * scale
    return ceil(scroll_extent / max(reset_distance, 1))


def _ordered_team_location(num):
    page_count = (num - 1) // ORDERED_TEAM_PAGE_SIZE
    logical_page_start = page_count * ORDERED_TEAM_PAGE_SIZE + 1
    visible_page_start = min(logical_page_start, ORDERED_TEAM_LAST_PAGE_START)
    return page_count, num - visible_page_start


def _ordered_team_click_offset(page_count, team_order):
    offset = ORDERED_TEAM_ROW_HEIGHT * team_order
    if page_count == ORDERED_TEAM_LAST_PAGE_INDEX:
        offset += ORDERED_TEAM_BOTTOM_PAGE_OFFSET
    return offset


@begin_and_finish_time_log(task_name="寻找队伍")
# 找队
def select_battle_team(num):
    scale = cfg.set_win_size / 1440
    my_position = [0, 150 * scale]
    find = False
    while auto.take_screenshot() is None:
        continue
    if auto.find_element("home/first_prompt_assets.png", model="clam", threshold=0.9):
        if not auto.click_element("home/back_assets.png", model="normal", offset=False):
            auto.click_element("home/back2_assets.png", model="normal", offset=False)
    if identify_position := auto.find_element("teams/identify_assets.png", take_screenshot=True):
        if not IS_WINDOWS and not cfg.simulator:
            if SteamTeamList(auto, identify_position, scale).select(num, cfg.select_team_by_order):
                log.info(f"已从选中标题验证队伍 # {num}")
                return True
            log.warning(f"无法验证队伍 # {num}，不确认编队")
            return False
        position = [identify_position[0] - 2150 * scale, identify_position[1] + 215 * scale]
        auto.mouse_click(1, 1)
        my_position[0] += position[0]
        my_position[1] += position[1]
        auto.mouse_click(my_position[0], my_position[1])
        sleep(0.5)
        reset_distance = _team_list_reset_swipe_distance(
            my_position[1], cfg.set_win_size, scale
        )
        reset_swipe_count = _team_list_reset_swipe_count(reset_distance, scale)
        for _ in range(reset_swipe_count):
            auto.mouse_swipe_for_team_scroll(
                my_position[0], my_position[1], dy=reset_distance, duration=0.3
            )
        sleep(0.75)
        first_position = [position[0], position[1] + 70 * scale]
        if cfg.select_team_by_order:
            team_range, team_order = _ordered_team_location(num)
            for page_index in range(1, team_range + 1):
                ordered_page_distance = _ordered_team_page_swipe_distance(page_index)
                auto.mouse_swipe_for_team_scroll(
                    first_position[0],
                    first_position[1] + 375 * scale,
                    dy=-ordered_page_distance * scale,
                    duration=0.3,
                )
                sleep(1)
            auto.mouse_click(
                first_position[0],
                first_position[1]
                + _ordered_team_click_offset(team_range, team_order) * scale,
            )
            log.info(f"成功找到队伍 # {num}")
            sleep(1)
            return True
        else:
            team_name_zh = "编队#" + str(num)
            team_name_en = [f"TEAMS #{num}", f"TEAMS#{num}", f"TFAMS#{num}"]
            position_bbox = (0, 0, position[0] + 130 * scale, position[1] + 600 * scale)
            for i in range(10):
                while auto.take_screenshot() is None:
                    continue
                if team_position := auto.find_language_text(team_name_zh, team_name_en, my_crop=position_bbox):
                    auto.mouse_action_with_pos(team_position, offset=False)
                    find = True
                    break
                auto.mouse_swipe_for_team_scroll(
                    first_position[0],
                    first_position[1] + 375 * scale,
                    dy=-NAMED_TEAM_PAGE_SWIPE_DISTANCE * scale,
                    duration=0.3,
                )
                sleep(1)
                while auto.take_screenshot() is None:
                    continue
            if find:
                msg = f"成功找到队伍 # {num}"
                log.info(msg)
                sleep(1)
                return True
            else:
                msg = f"找不到队伍 # {num}"
                log.info(msg)
                return False


def prepare_lux_roster(start_button, *, roster=None):
    """Apply the requested order or keep the game's saved order, verifying before Start."""
    from module.ocr import ocr
    from utils.image_utils import ImageUtils

    scale = cfg.set_win_size / 1440
    if roster is not None:
        auto.mouse_to_blank()
    left, top, right, bottom = ImageUtils.get_bbox(ImageUtils.load_image(start_button))
    count_area = (
        max(0, int(left - 25 * scale)), max(0, int(top - 150 * scale)),
        int(right + 25 * scale), int(bottom - 85 * scale),
    )

    def read_count(frame=None):
        if frame is None:
            frame = auto.take_screenshot()
        if frame is None:
            return None
        if counts := read_participant_count(auto.get_text_from_screenshot(count_area)):
            return counts
        # When the EXP roster is empty, the zero in 0/12 is dimmed without
        # dimming the slash or limit. Read the counter alone with lifted shadows.
        w, h = frame.size
        digits = frame.crop((round(w * 1140 / 1280), round(h * 496 / 720),
                             round(w * 1222 / 1280), round(h * 549 / 720))).convert("L")
        boosted = digits.point(lambda value: max(0, min(255, (value - 34) * 5)))
        result = ocr.run(boosted.resize((boosted.width * 3, boosted.height * 3)))
        return read_participant_count(result.txts or [])

    for _ in range(3):
        if counts := read_count():
            break
    else:
        log.warning("刷本编队：未能读取出战人数，取消开战")
        return False

    selected, limit = counts
    if roster is not None:
        return _apply_mirror_roster(roster, counts, read_count, scale)
    log.info(f"刷本编队：保存的出战人数 {selected}/{limit}")
    if selected > limit:
        removed = deal_with_spills(counts=counts)
        log.info(f"刷本编队：尝试取消出战顺序 {removed}")
        for _ in range(3):
            if updated := read_count():
                if updated == (limit, limit):
                    log.info(f"刷本编队：已验证出战人数 {limit}/{limit}")
                    return True
        log.warning("刷本编队：缩编后未验证达到关卡上限，取消开战")
        return False
    return selected > 0


def deal_with_spills(*, counts=None):
    import cv2
    import numpy as np

    from module.ocr import ocr
    from utils.image_utils import ImageUtils

    scale = cfg.set_win_size / 1440
    sinner_nums_bbox = ImageUtils.get_bbox(ImageUtils.load_image("battle/normal_to_battle_assets.png"))
    sinner_nums_bbox = (
        sinner_nums_bbox[0],
        sinner_nums_bbox[1] - 115 * scale,
        sinner_nums_bbox[2],
        sinner_nums_bbox[3] - 115 * scale,
    )
    sc = ImageUtils.crop(np.array(auto.screenshot), sinner_nums_bbox)
    sc = cv2.bitwise_not(sc)
    mask = cv2.inRange(sc, 220, 255)
    mask = cv2.bitwise_not(mask)
    background = np.zeros((300, 300), dtype=np.uint8)
    h, w = mask.shape[:2]
    y_off = (300 - h) // 2
    x_off = (300 - w) // 2
    background[y_off : y_off + h, x_off : x_off + w] = mask
    removed = []
    try:
        if counts is None:
            result = ocr.run(background)
            ocr_result = "".join(result.txts or [])
            log.debug(f"对于配队人数OCR得到：{ocr_result}")
            if match := re.search(r"(\d{1,2})\s*/\s*(\d{1,2})", ocr_result):
                counts = int(match[1]), int(match[2])
        if counts:
            now, max = counts
            if now > max:
                all_selected = auto.find_element("teams/selected.png", find_type="image_with_multiple_targets")
                kernel = np.ones((3, 3), np.uint8)
                candidates = {}
                for selected in all_selected or []:
                    try:
                        order_bbox = (
                            selected[0] - 40 * scale,
                            selected[1] - 120 * scale,
                            selected[0] + 40 * scale,
                            selected[1] - 30 * scale,
                        )
                        sc2 = ImageUtils.crop(np.array(auto.screenshot), order_bbox)
                        background2 = np.zeros((300, 300), dtype=np.uint8)
                        h, w = sc2.shape[:2]
                        y_off = (300 - h) // 2
                        x_off = (300 - w) // 2
                        background2[y_off : y_off + h, x_off : x_off + w] = sc2
                        result = ocr.run(background2)
                        ocr_result = [result.txts[i] for i in range(len(result.txts))]
                        ocr_result = "".join(ocr_result)
                        if ocr_result == "G":
                            ocr_result = "6"
                        if int(ocr_result) == 1:
                            # 再腐蚀 3 次
                            background2 = cv2.erode(background2, kernel, iterations=3)
                            # 再膨胀 2 次
                            background2 = cv2.dilate(background2, kernel, iterations=2)
                            result = ocr.run(background2)
                            ocr_result = [result.txts[i] for i in range(len(result.txts))]
                            ocr_result = "".join(ocr_result)
                        order = int(ocr_result)
                        if max < order <= now:
                            candidates.setdefault(order, []).append(selected)
                    except:
                        continue
                # Read all portraits before clicking, then remove the end first.
                if all(len(candidates.get(order, ())) == 1 for order in range(max + 1, now + 1)):
                    for order in range(now, max, -1):
                        if auto.mouse_click(*candidates[order][0]) is False:
                            break
                        removed.append(order)
    except:
        pass
    return removed


@begin_and_finish_time_log(task_name="检查队伍剩余战斗力")
def check_team():
    # 至少还有5人可以战斗
    sinner_nums = [f"{a}/{b}" for b in range(5, 10) for a in range(5, b + 1)]
    if auto.find_element(sinner_nums, find_type="text"):
        return True
    else:
        return False


@begin_and_finish_time_log(task_name="加载编队码")
def load_team_code_in_game(team_code: str) -> bool:
    """在游戏中加载编队码

    Args:
        team_code: 编队码字符串

    Returns:
        成功返回 True，失败返回 False
    """
    # 验证当前在队伍选择界面
    if not auto.find_element("mirror/road_to_mir/select_team_confirm_assets.png"):
        log.warning("未在队伍选择界面，跳过编队码加载")
        return False

    # 最多重试3次
    max_retries = 3
    for _ in range(1, max_retries + 1):
        # 截图
        while auto.take_screenshot() is None:
            continue

        # 点击队伍代码按钮
        auto.click_element("teams/team_code_assets.png")
        sleep(1)

        # 查找并点击加载编队码按钮
        auto.click_element("teams/load_team_code_button_assets.png", take_screenshot=True)
        sleep(1)

        # 查找根据取消按钮判断输入框是否出现
        if not auto.find_element("teams/team_code_cancel_button_assets.png", take_screenshot=True):
            # 尝试点击取消按钮返回
            auto.mouse_click_blank()
            sleep(1)
            continue

        # 使用 input_text(text) 直接输入编队码
        auto.input_text(team_code)
        sleep(0.5)  # 等待输入完成

        # 点击确认按钮，最多重试 3 次
        for _ in range(3):
            if auto.click_element("teams/team_code_confirm_button_assets.png", take_screenshot=True):
                sleep(1)
            else:
                break

        # 验证返回队伍选择界面
        if auto.find_element("teams/team_code_assets.png", take_screenshot=True):
            return True
        else:
            auto.click_element("teams/team_code_cancel_button_assets.png")
            sleep(1)

    auto.mouse_click(100, 100)  # 点击左上角关闭
    log.warning(f"加载编队码失败，已重试{max_retries}次: {team_code}")
    return False
