from module.automation import auto

LEGEND_ASSET = "mirror/road_in_mir/legend_assets.png"
MAP_SETTINGS_ASSET = "mirror/road_in_mir/setting_assets.png"
CURRENT_BUS_ASSET = "mirror/mybus_default_distance.png"


def is_mirror_map(*, take_screenshot: bool = False) -> bool:
    if auto.find_element(LEGEND_ASSET, take_screenshot=take_screenshot):
        return True
    if auto.screenshot is None or auto.screenshot.size != (1280, 720):
        return False

    # 720p 的地图图例可能略低于 0.80。仅当设置按钮和当前巴士同时确认在地图上时放宽。
    return bool(
        auto.find_element(LEGEND_ASSET, threshold=0.76, model="clam")
        and auto.find_element(MAP_SETTINGS_ASSET, model="clam")
        and auto.find_element(CURRENT_BUS_ASSET, model="clam")
    )
