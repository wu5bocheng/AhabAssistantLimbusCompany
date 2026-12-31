import pytest

from module.lux_run import LuxOutcome, classify_lux_settlement, parse_lux_request, read_lux_level


@pytest.mark.parametrize(("confirm", "dead", "reward", "headings", "expected"), [
    (True, False, None, [], LuxOutcome.UNKNOWN),
    (True, False, None, ["Defeat"], LuxOutcome.DEFEAT),
    (True, False, "EXP", ["Victory"], LuxOutcome.UNKNOWN),
    (True, False, "thread", [], LuxOutcome.VICTORY),
    (True, False, None, ["BATTLE WON"], LuxOutcome.VICTORY),
    (True, False, "thread", ["DEFEAT"], LuxOutcome.UNKNOWN),
    (False, True, None, [], LuxOutcome.DEFEAT),
    (False, False, "thread", ["Victory"], None),
])
def test_outcome_uses_evidence_from_the_same_frame(confirm, dead, reward, headings, expected):
    result = classify_lux_settlement("thread", confirm=confirm, all_dead=dead, reward=reward, headings=headings)
    assert (result[0] if result else None) == expected


def test_counts_are_bounded_and_stage_is_not_guessed_from_cost():
    assert parse_lux_request(["xp-only", "10"]) == ("EXP", 10)
    assert parse_lux_request(["thread-only", "3"]) == ("thread", 3)
    for count in ("-1", "0", "100", "１２", "10.0"):
        with pytest.raises(ValueError):
            parse_lux_request(["xp-only", count])
    assert read_lux_level(["Lv. 50", "Cost: 3"]) == 50
    assert read_lux_level(["Difficulty Ly60"]) == 60
    assert read_lux_level(["Difficulty Lv6O"]) == 60
    assert read_lux_level(["Difficulty Lv5O"]) == 50
    assert read_lux_level(["Difficulty Lv6O", "Lv50"]) is None
    assert read_lux_level(["Ly60"]) is None
    assert read_lux_level(["Lv. 50", "Lv. 40"]) is None
    assert read_lux_level(["Cost: 3"]) is None
