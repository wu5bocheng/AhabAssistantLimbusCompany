"""Dismiss the game's attendance event panel before navigating underneath it."""
import re
from time import sleep

from module.automation import auto
from module.logger import log


def dismiss_attendance_popup():
    if auto.screenshot is None:
        return False
    w, h = auto.screenshot.size
    try:
        # The panel's title and explanatory text sit above its reward grid.
        texts = auto.get_text_from_screenshot((round(.07 * w), round(.10 * h),
                                               round(.67 * w), round(.34 * h)))
        title = re.sub(r"[^a-z]", "", " ".join(texts or []).lower())
    except Exception:
        return False
    # Do not click a generic X or accept a purchase prompt. This is the
    # distinctive attendance panel, not an arbitrary event or shop.
    if not re.search(r"attendancechecke[vu]ent", title) or "attendancechecks" not in title:
        return False
    # Close is at the upper-right corner of this particular panel.
    log.info("检测到签到活动弹窗，关闭后继续导航")
    auto.mouse_click(round(.903 * w), round(.224 * h))
    sleep(.5)
    return True
