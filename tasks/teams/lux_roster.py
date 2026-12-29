"""Luxcavation roster verification; never start battle without confirmed participants."""

from time import sleep

from module.automation import auto
from module.config import cfg
from module.logger import log
from module.lux_team import read_participant_count
from tasks import all_sinners_name_zh

from .team_formation import _roster_grid, clean_team, deal_with_spills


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

    def verify(expected, *, require_count=False, frames=3):
        # Hovering a portrait can cover its selected badge with a tooltip.
        auto.mouse_to_blank()
        empty_frames = 0
        for _ in range(frames):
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
            if not require_count and not expected and observed is None and slots == expected and auto.find_element(
                "teams/identify_assets.png", model="clam"
            ):
                empty_frames += 1
            else:
                empty_frames = 0
            log.debug(f"刷本编队校验：预期 {sorted(expected)}，人数 {observed}，选中 {slots}")
        return empty_frames == frames

    previous = _selected_roster_slots(positions, scale)
    if previous is None or len(previous) != selected:
        log.warning("刷本编队：当前已选头像与人数不一致，取消开战")
        return False

    def toggle(slot, expected, following):
        for attempt in range(2):
            if auto.mouse_click(*positions[slot - 1]) is False:
                return False
            # Let the game receive the click before moving the cursor off the card.
            sleep(max(0.3, cfg.mouse_action_interval))
            # The portrait badge and participant OCR can settle on different
            # frames. Wait for both before considering a second toggle.
            if verify(following, frames=5):
                return True
            if attempt == 0 and verify(expected):
                continue  # It is safe to retry only when the roster did not change.
            return False
        return False

    expected = previous
    if previous:
        confirmed = clean_team(anchor=anchor)
        # A missing confirm template or a dispatched click is not evidence of
        # clearing. While the modal is open, badges can be hidden. Require the
        # explicit zero count before accepting the bulk clear.
        if verify(set(), require_count=True) and not auto.find_element(
            "teams/clear_selection_confirm_assets.png", model="normal"
        ):
            expected = set()
            log.info("刷本编队：已核对批量清空")
        elif verify(previous) and not auto.find_element(
            "teams/clear_selection_confirm_assets.png", model="normal"
        ):
            log.warning(f"刷本编队：批量清空未生效（确认点击={confirmed}），逐个取消原出战角色")
        else:
            log.warning(f"刷本编队：批量清空后无法验证原名单（确认点击={confirmed}），取消开战")
            return False
    # The fallback is safe only after confirming the original roster is intact.
    for slot in sorted(expected):
        following = expected - {slot}
        if not toggle(slot, expected, following):
            log.warning(f"刷本编队：未验证取消 {all_sinners_name_zh[slot - 1]}，取消开战")
            return False
        expected = following
    if not previous and not verify(set()):
        log.warning("刷本编队：未验证空出战名单，取消开战")
        return False

    # The game gives each newly selected portrait the next deployment number.
    # Starting at zero and checking each addition verifies both membership and order.
    for slot in desired:
        following = expected | {slot}
        if not toggle(slot, expected, following):
            log.warning(f"刷本编队：第 {len(following)} 位未验证为 {all_sinners_name_zh[slot - 1]}，取消开战")
            return False
        expected = following
    names = " → ".join(all_sinners_name_zh[slot - 1] for slot in desired)
    log.info(f"刷本编队：已核对镜牢出战顺序 {names}（{len(desired)}/{limit}，配置 {len(roster)} 人）")
    return True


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

