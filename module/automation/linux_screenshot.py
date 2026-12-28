"""Linux capture policy; shared screenshot dispatch stays in screenshot.py."""

from collections.abc import Callable

from PIL import Image

from module.config import cfg
from module.game_and_screen import screen
from module.logger import log
from module.platform_compat import is_wayland_session, uses_x11_background_input


def capture(gray: bool, desktop_capture: Callable[[bool], Image.Image]) -> Image.Image | None:
    if not uses_x11_background_input(cfg.win_input_type):
        screen.handle.bring_window_into_view(not cfg.background_click)
    # Linux/X11：后台读取离屏窗口内容，禁止回退到桌面裁剪。
    if not _window_is_ready():
        return None
    try:
        image = take_screenshot_x11(gray)
        if _frame_is_usable(image):
            return image
        # 冷启动时 X11 窗口可能已经创建，但游戏还没有开始绘制。
        # 空帧不能交给识别流程，否则 back_init_menu 会退回到默认的
        # (1, 1) 点击分支。
        log.debug("Linux 游戏窗口尚未绘制有效画面，等待下一帧")
        return None
    except Exception as e:
        if is_wayland_session():
            # XWayland 根窗口不能代表 Wayland 桌面，禁止使用该回退画面。
            log.debug(f"XWayland 游戏窗口截图失败，请保持游戏窗口可见: {e}")
            return None
        if uses_x11_background_input(cfg.win_input_type) or not screen.handle.isActive:
            log.debug("后台窗口截图失败，跳过可能包含遮挡层的桌面截图")
            return None
        log.debug(f"X11窗口截图失败，尝试全屏捕获，错误信息：{e}")
    try:
        image = take_screenshot_mss(gray)
        if _frame_is_usable(image):
            return image
        log.debug("Linux 全屏截图为空，等待游戏画面就绪")
        return None
    except Exception as e:
        msg = f"mss全屏截图失败，尝试使用pyautogui截图，错误信息：{e}"
        log.debug(msg)
        try:
            image = desktop_capture(gray)
            if _frame_is_usable(image):
                return image
            log.debug("Linux pyautogui截图为空，等待游戏画面就绪")
            return None
        except Exception as e2:
            msg = f"pyautogui截图失败，错误信息：{e2}"
            log.debug(msg)
            return None


def _window_is_ready() -> bool:
    """判断 Linux 下游戏窗口是否已有可用的客户区。"""
    try:
        if not screen.handle.is_viewable:
            return False
        left, top, right, bottom = screen.handle.rect(True)
    except Exception as e:
        log.debug(f"读取 Linux 游戏窗口区域失败，等待窗口就绪: {e}")
        return False
    if right <= left or bottom <= top:
        log.debug("Linux 游戏窗口区域无效，等待窗口就绪")
        return False
    return True


def _frame_is_usable(image: Image.Image | None) -> bool:
    """过滤窗口已出现但尚未绘制的空帧，避免误触发默认点击。"""
    if image is None or image.width <= 0 or image.height <= 0:
        return False
    try:
        return image.convert("L").getbbox() is not None
    except Exception:
        return False


def take_screenshot_x11(gray: bool = True) -> Image.Image:
    """按输入模式读取窗口内容，保证截图和输入有一致的遮挡语义。"""
    image = screen.handle.capture_window_image(offscreen=uses_x11_background_input(cfg.win_input_type))
    if image is None:
        raise RuntimeError("窗口图像读取失败")
    if gray:
        image = image.convert("L")
    return image


def take_screenshot_mss(gray: bool = True) -> Image.Image:
    """全屏捕获后按窗口区域裁剪（Linux 下替代 GDI BitBlt 方案）"""
    import mss

    monitor = screen.handle.monitor_info["Monitor"]
    left, top, right, bottom = monitor
    width, height = right - left, bottom - top
    if width <= 0 or height <= 0:
        raise ValueError(f"无效的显示器区域: {monitor}")

    # Failed XCB visual probing can leave an open connection on Xvnc.
    with mss.MSS(backend="xlib") as sct:
        raw = sct.grab({"left": left, "top": top, "width": width, "height": height})
        image = Image.frombytes("RGB", raw.size, raw.rgb)

    if gray:
        image = image.convert("L")

    win_left, win_top, win_right, win_bottom = screen.handle.rect(True)
    crop_box = (
        max(win_left - left, 0),
        max(win_top - top, 0),
        min(win_right - left, image.width),
        min(win_bottom - top, image.height),
    )
    image = image.crop(crop_box)
    return image
