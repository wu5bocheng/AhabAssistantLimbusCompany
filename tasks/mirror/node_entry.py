from time import sleep

from module.automation import auto
from module.logger import log

_ENTER_ASSET = "mirror/road_in_mir/enter_assets.png"
_ENTER_SETTLE_SECONDS = 0.75


def find_node_enter(*, take_screenshot: bool = False) -> tuple[int, int] | None:
    return auto.find_element(_ENTER_ASSET, take_screenshot=take_screenshot, additional_stack=1)


def confirm_node_entry(position: tuple[int, int]) -> bool:
    """Click Enter and verify the panel closed. Retry once only from a fresh match."""
    for attempt in range(2):
        if auto.mouse_action_with_pos(position, offset=False) is False:
            log.debug("未能发送镜牢节点进入点击")
        # Give the game time to consume the input even if the previous frame is old.
        sleep(_ENTER_SETTLE_SECONDS)
        if auto.take_screenshot() is None:
            return False
        position = find_node_enter()
        if position is None:
            log.debug("镜牢节点确认面板已关闭")
            return True
        if attempt == 0:
            log.debug("镜牢节点进入按钮仍可见，重新定位后补点一次")
    log.debug("补点后镜牢节点进入按钮仍可见")
    return False
