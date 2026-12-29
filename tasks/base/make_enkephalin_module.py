import re
from datetime import datetime
from time import sleep
from typing import Callable
from uuid import uuid4

from module.automation import auto
from module.config import cfg
from module.decorator.decorator import begin_and_finish_time_log
from module.logger import log

from .retry import dismiss_level_cap_popup, retry
from .task_hooks import get_task_hooks

_MAX = "enkephalin/all_in_assets.png"
_CONFIRM = "enkephalin/enkephalin_confirm_assets.png"
_CANCEL = "enkephalin/enkephalin_cancel_assets.png"
_USE_LUNACY = "enkephalin/use_lunacy_assets.png"
_LUNACY_ICON = "enkephalin/lunacy_assets.png"
_PRICES = (26, 52, 78)


def _click_exchange_button(target):
    """These controls use the matched center, including at lower resolutions."""
    return auto.click_element(target, offset=False)


def _click_exchange_confirm(required_asset=None):
    """Only confirm a fresh frame with the expected panel/price."""
    for _ in range(3):
        if auto.take_screenshot() is not None and (
            required_asset is None or auto.find_element(required_asset)
        ):
            if _click_exchange_button(_CONFIRM):
                return True
        sleep(0.3)
    return False


def _module_has_insufficient_energy():
    """The disabled Confirm can still match its normal template; read the panel warning."""
    import cv2
    import numpy as np

    from module.ocr import ocr

    frame = auto.take_screenshot(gray=False)
    if frame is None:
        return False
    scale = frame.height / 720
    left, top, right, bottom = (round(value * scale) for value in (465, 478, 815, 551))
    pixels = np.asarray(frame.convert("RGB").crop((left, top, right, bottom)), dtype=np.int16)
    red, green, blue = np.moveaxis(pixels, -1, 0)
    warning = (red - green > 35) & (red - blue > 25)
    if not warning.any():
        return False
    mask = np.where(warning, 0, 255).astype(np.uint8)
    enlarged = cv2.resize(mask, (700, 146), interpolation=cv2.INTER_LINEAR)
    words = "".join("".join(ocr.run(enlarged).txts or ()).casefold().split())
    return "insufficientenkephalin" in words or any(
        text in words for text in ("脑啡肽不足", "脑啡肽数量不足", "脑啡肽不够", "体力不足")
    )


def _price_asset(price):
    return f"enkephalin/lunacy_spend_{price}_assets.png"


def _wait_for_lunacy_purchase(price, next_price):
    # A sent confirmation is never retried just because the view did not update.
    for _ in range(5):
        if auto.take_screenshot() is not None and not auto.find_element(_price_asset(price)):
            if next_price is not None and auto.find_element(_price_asset(next_price)):
                return True
            if next_price is None and auto.find_element(_LUNACY_ICON) and auto.find_element(_CANCEL):
                return True
        sleep(0.3)
    return False


def get_the_timing(return_time=False):
    if module_position := auto.find_element("enkephalin/lunacy_assets.png", take_screenshot=True):
        my_scale = cfg.set_win_size / 1440
        bbox = (
            module_position[0] - 200 * my_scale,
            module_position[1] + 150 * my_scale,
            module_position[0] + 600 * my_scale,
            module_position[1] + 220 * my_scale,
        )
        ocr_result = auto.find_text_element(None, my_crop=bbox, only_text=True)
        s = ""
        if ocr_result is not None:
            try:
                for ocr in ocr_result:
                    s += str(ocr)
                if ":" in s:
                    parts = s.split(":")
                    minute = int(parts[0][-2:])
                    seconds = int(parts[1][:2])
                    if return_time:
                        return minute * 60 + seconds
                    if minute >= 5 and seconds >= 20:
                        log.debug(f"生成下一点体力的时间为{minute}分{seconds}秒，符合葛朗台模式操作")
                        return True
            except:
                return False
        return False


def get_current_enkephalin():
    import cv2
    import numpy as np

    from module.ocr import ocr
    from utils.image_utils import ImageUtils

    enkephalin_bbox = ImageUtils.get_bbox(ImageUtils.load_image("enkephalin/enkephalin_now_bbox.png"))
    # 二值化可能抹掉斜杠或深色数字。先用同一帧的灰度图重试，省去等待下一帧的时间。
    for thresholds in ((110, None), (110, None), (150,)):
        try:
            screenshot = auto.take_screenshot()
            if screenshot is None:
                continue
            crop = ImageUtils.crop(np.asarray(screenshot), enkephalin_bbox)
            for threshold in thresholds:
                image = crop
                if threshold is not None:
                    _, image = cv2.threshold(crop, threshold, 255, cv2.THRESH_BINARY)
                texts = ocr.run(image).txts or ()
                text = "".join(texts).replace(" ", "")
                # 只取斜杠左边的完整数字，容忍斜杠前的杂点和右侧的箭头。
                if match := re.match(r"(\d+)\.?[/／]", text):
                    return int(match[1])
                # 高阈值下可能只剩当前值。拒绝把漏掉斜杠的两组数字拼成一个值。
                if threshold == 150 and len(texts) == 1 and re.fullmatch(r"\d{1,3}", texts[0].strip()):
                    return int(text)
        except (cv2.error, ValueError, TypeError):
            log.debug("读取当前体力失败，尝试下一帧", exc_info=True)
    return None


@begin_and_finish_time_log(task_name="体力换饼", calculate_time=False)
def make_enkephalin_module(
    cancel=True,
    skip=True,
    *,
    task_name: str = "体力换饼",
    on_stall: Callable[[str], None] | None = None,
):
    """体力换饼的模块
    Args:
        cancel (bool): 是否点击取消按钮 (即关闭换体界面)
        skip (bool): 是否遵循设置跳过换体 (优先于cfg.skip_enkephalin)
    """
    if skip and cfg.skip_enkephalin:
        return
    import time

    start_time = time.time()
    last_log_time = None
    use_lunacy_threshold = 0.8
    all_in_threshold = 0.8
    popup_marker_threshold = 0.7
    open_panel_click_cooldown = 0.5
    last_open_panel_click_time = 0.0

    while True:
        now_time = time.time()
        if auto.get_restore_time() is not None:
            start_time = max(start_time, auto.get_restore_time())
        if 60 > now_time - start_time > 20 and int(now_time - start_time) % 10 == 0:
            if last_log_time is None or now_time - last_log_time > 5:
                msg = f"已尝试{task_name}超过{int(now_time - start_time)}秒，如果非电脑硬件配置不足，请确认是否执行了正确的语言配置"
                log.warning(msg)
                last_log_time = now_time
        if now_time - start_time > 60:
            message = f"{task_name}超过1分钟未完成，返回失败"
            log.warning(message)
            try:
                frame = auto.take_screenshot(gray=False)
                if frame is not None:
                    directory = cfg.config_path.with_name("exchange-evidence")
                    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
                    path = directory / f"{datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex[:8]}.png"
                    frame.save(path, format="PNG")
                    log.warning(f"兑换失败截图已保存：{path.resolve()}")
            except Exception:
                log.warning("无法保存兑换画面", exc_info=True)
            stall_callback = on_stall or get_task_hooks().on_enkephalin_stall
            if stall_callback is not None:
                stall_callback(message)
            return False
        # 自动截图
        if auto.take_screenshot() is None:
            continue
        # The level-cap announcement can appear after back_init_menu has
        # accepted the home screen; its background icons remain matchable.
        if dismiss_level_cap_popup():
            continue
        auto.mouse_to_blank()
        if auto.find_element("base/update_close_assets.png", model="clam") and auto.find_element(
            "home/drive_assets.png", model="normal"
        ):
            auto.click_element("base/update_close_assets.png")
            from tasks.base.back_init_menu import back_init_menu

            back_init_menu()
            start_time = time.time()
            continue
        if auto.find_element("base/renew_confirm_assets.png", model="clam") and auto.find_element(
            "home/drive_assets.png", model="normal"
        ):
            auto.click_element("base/renew_confirm_assets.png")
            from tasks.base.back_init_menu import back_init_menu

            back_init_menu()
            start_time = time.time()
            continue
        panel_visible = bool(
            auto.find_element(_USE_LUNACY, threshold=use_lunacy_threshold)
            or auto.find_element(_CANCEL, threshold=popup_marker_threshold)
            or auto.find_element(_MAX, threshold=all_in_threshold)
        )
        if not panel_visible:
            if now_time - last_open_panel_click_time >= open_panel_click_cooldown and auto.click_element(
                "home/enkephalin_box_assets.png",
                threshold=0.75,
                offset=False,
            ):
                last_open_panel_click_time = now_time
                sleep(0.5)
            continue
        if auto.find_element(_MAX, threshold=all_in_threshold):
            insufficient = _module_has_insufficient_energy()
            if auto.take_screenshot() is None:
                continue
            if insufficient:
                log.info("体力不足 20，跳过脑啡肽模块兑换")
                return not cancel or bool(_click_exchange_button(_CANCEL))
            if not _click_exchange_button(_MAX):
                sleep(0.2)
                continue
            if not _click_exchange_confirm(_USE_LUNACY):
                log.error(f"{task_name}：已尝试点最大化，但没有提交确认")
                return False
            sleep(0.4)
            if retry() is False:
                log.error(f"{task_name}时因网络原因执行失败")
                return False
            if cancel:
                _click_exchange_button(_CANCEL)
            return True
        else:
            # 如果可见换体界面但不可见全换按钮, 则说明上次操作未恢复初始界面
            _click_exchange_button(_CANCEL)

        sleep(0.2)
        continue


def _open_lunacy_panel() -> bool:
    """合成当前体力后，在新截图上打开狂气兑换页。"""
    if make_enkephalin_module(cancel=False, skip=False, task_name="狂气换体") is False:
        return False
    if auto.take_screenshot() is None or not _click_exchange_button(_USE_LUNACY):
        log.error("无法打开狂气换体面板")
        return False
    sleep(0.5)
    return True


@begin_and_finish_time_log(task_name="狂气换体", calculate_time=False)
def lunacy_to_enkephalin(times=0):
    if times <= 0:
        return True
    if times > len(_PRICES):
        log.error(f"不支持的狂气换体次数: {times}")
        return False
    if not _open_lunacy_panel():
        return False

    waited_for_timing = False
    expected_after_conversion = None
    for index, price in enumerate(_PRICES[:times]):
        if auto.take_screenshot() is None:
            log.error("狂气换体时截图失败")
            return False
        if not auto.find_element(_price_asset(price)):
            if price == expected_after_conversion:
                log.error(f"合成模块后未能重新确认 {price} 狂气档，停止后续购买")
                return False
            continue
        if cfg.Dr_Grandet_mode and not waited_for_timing:
            while get_the_timing() is False:
                sleep(2)
            waited_for_timing = True
        if not _click_exchange_confirm(_price_asset(price)):
            log.error(f"{price} 狂气档：确认按钮未就绪，未提交购买")
            return False
        sleep(1)
        following = _PRICES[index + 1] if index + 1 < len(_PRICES) else None
        if retry() is False or not _wait_for_lunacy_purchase(price, following):
            log.error(f"{price} 狂气档：确认后未验证到档位更新，停止后续购买")
            return False
        log.info(f"{price} 狂气档：已观察到档位更新")

        if index + 1 < times:
            # Purchasing once can leave stamina above its cap and disable the
            # next confirmation. Make room before attempting another purchase.
            if not _click_exchange_button(_CANCEL):
                log.error(f"{price} 狂气档付款已验证，但未能关闭面板以合成模块")
                return False
            if not _open_lunacy_panel():
                log.error(f"{price} 狂气档付款已验证，但未能合成模块并重新打开狂气面板")
                return False
            expected_after_conversion = following

    if not _click_exchange_button(_CANCEL):
        if not auto.find_element("home/enkephalin_box_assets.png"):
            log.error("无法关闭狂气换体面板")
            return False
    sleep(0.5)
    return make_enkephalin_module(skip=False)

