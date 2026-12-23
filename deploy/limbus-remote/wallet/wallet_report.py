"""Versioned resource observations shared by AALC and the Discord reporter."""

import json

BALANCES = ("boxes", "modules", "enkephalin", "enkephalin_cap", "lunacy")
PREFIX = "LIMBUS_WALLET_V1 "


def _amounts(reading):
    if not isinstance(reading, dict):
        return {}
    return {
        key: reading[key]
        for key in BALANCES
        if type(reading.get(key)) is int and 0 <= reading[key] <= 99_999_999
        and (key != "enkephalin_cap" or reading[key] > 0)
    }


def build_report(before, after):
    b, a = _amounts(before), _amounts(after)
    report = {"before": b, "after": a}
    if "lunacy" in b and "lunacy" in a and b["lunacy"] >= a["lunacy"]:
        report["lunacy_spent"] = b["lunacy"] - a["lunacy"]
    if "modules" in b and "modules" in a:
        report["module_change"] = a["modules"] - b["modules"]
    return report


def read_event(message):
    if not message.startswith(PREFIX) or len(message) > 2048:
        return None
    try:
        raw = json.loads(message[len(PREFIX):])
    except (ValueError, RecursionError):
        return None
    if not isinstance(raw, dict) or not all(isinstance(raw.get(k), dict) for k in ("before", "after")):
        return None
    return build_report(raw["before"], raw["after"])


def describe(report):
    b, a = report["before"], report["after"]

    def number(r, key):
        value = r.get(key)
        return f"{value:,}" if value is not None else "未识别"

    def stamina(r):
        if "enkephalin" not in r:
            return "未识别"
        return f'{number(r, "enkephalin")}/{number(r, "enkephalin_cap")}'

    modules = f"（净变化 {report['module_change']:+,}）" if "module_change" in report else ""
    if "lunacy_spent" in report:
        spend = f"{report['lunacy_spent']:,}"
    else:
        spend = "未识别"
    return "\n".join((
        "**资源（兑换前 → 兑换后）**",
        f'饼（模块）：{number(b, "modules")} → {number(a, "modules")}{modules}',
        f'脑啡肽盒：{number(b, "boxes")} → {number(a, "boxes")}',
        f"体力：{stamina(b)} → {stamina(a)}",
        f'狂气：{number(b, "lunacy")} → {number(a, "lunacy")} · 净消耗：{spend}',
    ))
