import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from meridian.core import (
    PROFILES,
    BudgetExceeded,
    BudgetGovernor,
    BudgetLimits,
    ConfigError,
    DeadlineExceeded,
    FixedClock,
    KillSwitch,
    KillSwitchEngaged,
    Resource,
    load_profiles,
    profile_limits,
)

START = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)


def limits(calls: int = 5, tokens: int = 1000, tools: int = 3, depth: int = 2) -> BudgetLimits:
    return BudgetLimits(calls, tokens, tools, depth, max_duration_s=60, max_parallel=2)


def governor(**kwargs: int) -> tuple[BudgetGovernor, FixedClock]:
    clock = FixedClock(START)
    return BudgetGovernor(limits(**kwargs), clock=clock), clock


def test_profiles_match_blueprint_table() -> None:
    assert set(PROFILES) == {"lightweight", "standard", "breaking", "deep"}
    light, deep = PROFILES["lightweight"], PROFILES["deep"]
    assert (light.max_llm_calls, light.max_tokens, light.max_tool_calls) == (10, 30_000, 8)
    assert (light.max_depth, light.max_duration_s, light.max_parallel) == (1, 120, 2)
    assert (deep.max_llm_calls, deep.max_tokens, deep.max_tool_calls) == (500, 2_500_000, 400)
    assert (deep.max_depth, deep.max_duration_s) == (4, 7_200)
    std = PROFILES["standard"]
    assert (std.max_llm_calls, std.max_tokens, std.max_tool_calls) == (60, 250_000, 40)
    brk = PROFILES["breaking"]
    assert (brk.max_llm_calls, brk.max_tokens, brk.max_tool_calls) == (150, 600_000, 120)


def test_reserve_commit_updates_usage_and_remaining() -> None:
    gov, _ = governor()
    reservation = gov.reserve(Resource.LLM_CALLS, 2)
    assert gov.remaining(Resource.LLM_CALLS) == 3  # reserved counts against remaining
    reservation.commit()
    snap = gov.snapshot()
    assert snap.used[Resource.LLM_CALLS] == 2
    assert snap.reserved[Resource.LLM_CALLS] == 0
    assert snap.remaining[Resource.LLM_CALLS] == 3


def test_release_gives_budget_back() -> None:
    gov, _ = governor()
    reservation = gov.reserve(Resource.TOKENS, 800)
    reservation.release()
    assert gov.remaining(Resource.TOKENS) == 1000
    assert gov.snapshot().used[Resource.TOKENS] == 0


def test_exceeding_a_limit_raises_and_changes_nothing() -> None:
    gov, _ = governor(calls=2)
    gov.reserve(Resource.LLM_CALLS, 2).commit()
    with pytest.raises(BudgetExceeded) as info:
        gov.reserve(Resource.LLM_CALLS, 1)
    assert info.value.resource is Resource.LLM_CALLS
    assert info.value.remaining == 0
    assert gov.snapshot().used[Resource.LLM_CALLS] == 2


def test_try_reserve_returns_none_instead_of_raising() -> None:
    gov, _ = governor(tools=1)
    assert gov.try_reserve(Resource.TOOL_CALLS, 1) is not None
    assert gov.try_reserve(Resource.TOOL_CALLS, 1) is None


def test_context_manager_releases_when_not_committed() -> None:
    gov, _ = governor()
    with pytest.raises(RuntimeError), gov.reserve(Resource.LLM_CALLS, 1):
        raise RuntimeError("provider crashed")
    assert gov.remaining(Resource.LLM_CALLS) == 5
    assert gov.snapshot().used[Resource.LLM_CALLS] == 0


def test_context_manager_keeps_committed_usage() -> None:
    gov, _ = governor()
    with gov.reserve(Resource.LLM_CALLS, 1) as reservation:
        reservation.commit()
    assert gov.snapshot().used[Resource.LLM_CALLS] == 1


def test_double_commit_rejected_and_double_release_harmless() -> None:
    gov, _ = governor()
    reservation = gov.reserve(Resource.LLM_CALLS, 1)
    reservation.commit()
    with pytest.raises(RuntimeError):
        reservation.commit()
    reservation.release()  # no-op after settlement
    assert gov.snapshot().used[Resource.LLM_CALLS] == 1


def test_token_overrun_is_recorded_not_hidden() -> None:
    gov, _ = governor(tokens=1000)
    reservation = gov.reserve(Resource.TOKENS, 900)
    reservation.commit(actual=1200)  # the model produced more than estimated
    snap = gov.snapshot()
    assert snap.used[Resource.TOKENS] == 1200
    assert snap.overrun[Resource.TOKENS] == 200
    assert snap.remaining[Resource.TOKENS] == 0
    with pytest.raises(BudgetExceeded):
        gov.reserve(Resource.TOKENS, 1)


def test_depth_check() -> None:
    gov, _ = governor(depth=2)
    gov.check_depth(2)
    with pytest.raises(BudgetExceeded) as info:
        gov.check_depth(3)
    assert info.value.resource is Resource.DEPTH
    with pytest.raises(ValueError):
        gov.reserve(Resource.DEPTH, 1)


def test_child_spend_is_charged_to_parent() -> None:
    gov, _ = governor(calls=10)
    child = gov.child("claim-1", limits(calls=4))
    child.reserve(Resource.LLM_CALLS, 3).commit()
    assert child.snapshot().used[Resource.LLM_CALLS] == 3
    assert gov.snapshot().used[Resource.LLM_CALLS] == 3
    assert child.name == "investigation/claim-1"


def test_child_limit_applies_even_when_parent_has_room() -> None:
    gov, _ = governor(calls=10)
    child = gov.child("claim-1", limits(calls=2))
    child.reserve(Resource.LLM_CALLS, 2).commit()
    with pytest.raises(BudgetExceeded) as info:
        child.reserve(Resource.LLM_CALLS, 1)
    assert info.value.scope == "investigation/claim-1"


def test_parent_limit_applies_to_children_and_rolls_back() -> None:
    gov, _ = governor(calls=3)
    a = gov.child("a", limits(calls=3))
    b = gov.child("b", limits(calls=3))
    a.reserve(Resource.LLM_CALLS, 2).commit()
    with pytest.raises(BudgetExceeded) as info:
        b.reserve(Resource.LLM_CALLS, 2)
    assert info.value.scope == "investigation"
    # nothing leaked into b's reserved counter by the failed attempt
    assert b.snapshot().reserved[Resource.LLM_CALLS] == 0
    assert gov.snapshot().reserved[Resource.LLM_CALLS] == 0
    b.reserve(Resource.LLM_CALLS, 1).commit()


def test_kill_switch_stops_new_reservations_everywhere() -> None:
    switch = KillSwitch()
    gov = BudgetGovernor(limits(), clock=FixedClock(START), kill_switch=switch)
    child = gov.child("claim", limits())
    child.reserve(Resource.LLM_CALLS, 1).commit()
    switch.engage("operator stop")
    with pytest.raises(KillSwitchEngaged):
        child.reserve(Resource.LLM_CALLS, 1)
    with pytest.raises(KillSwitchEngaged):
        gov.reserve(Resource.TOOL_CALLS, 1)
    assert gov.exhausted() and child.exhausted()
    switch.disengage()
    child.reserve(Resource.LLM_CALLS, 1).commit()


def test_deadline_enforced_with_fixed_clock() -> None:
    gov, clock = governor()
    gov.reserve(Resource.LLM_CALLS, 1).commit()
    assert gov.seconds_remaining() == 60
    clock.advance(timedelta(seconds=61))
    assert gov.seconds_remaining() == 0
    with pytest.raises(DeadlineExceeded):
        gov.reserve(Resource.LLM_CALLS, 1)
    assert gov.exhausted()


def test_child_deadline_cannot_outlive_parent() -> None:
    clock = FixedClock(START)
    parent = BudgetGovernor(BudgetLimits(5, 100, 5, 2, max_duration_s=30), clock=clock)
    child = parent.child("long", BudgetLimits(5, 100, 5, 2, max_duration_s=3600))
    assert child.seconds_remaining() == 30
    clock.advance(timedelta(seconds=31))
    with pytest.raises(DeadlineExceeded):
        child.reserve(Resource.LLM_CALLS, 1)


def test_exhausted_when_calls_used_up() -> None:
    gov, _ = governor(calls=1)
    assert not gov.exhausted()
    gov.reserve(Resource.LLM_CALLS, 1).commit()
    assert gov.exhausted()


def test_split_limits() -> None:
    sliced = PROFILES["standard"].split(4)
    assert sliced.max_llm_calls == 15
    assert sliced.max_tokens == 62_500
    assert sliced.max_tool_calls == 10
    assert sliced.max_depth == 2 and sliced.max_parallel == 4
    with pytest.raises(ValueError):
        PROFILES["standard"].split(0)


def test_invalid_limits_and_amounts_rejected() -> None:
    with pytest.raises(ValueError):
        BudgetLimits(-1, 0, 0, 0, 0)
    with pytest.raises(ValueError):
        BudgetLimits(1, 1, 1, 1, -5)
    gov, _ = governor()
    with pytest.raises(ValueError):
        gov.reserve(Resource.LLM_CALLS, -1)
    reservation = gov.reserve(Resource.LLM_CALLS, 1)
    with pytest.raises(ValueError):
        reservation.commit(actual=-3)


def test_concurrent_reservations_never_exceed_limit() -> None:
    gov = BudgetGovernor(limits(calls=50), clock=FixedClock(START))
    successes: list[int] = []
    lock = threading.Lock()

    def worker() -> None:
        reservation = gov.try_reserve(Resource.LLM_CALLS, 1)
        if reservation is not None:
            reservation.commit()
            with lock:
                successes.append(1)

    threads = [threading.Thread(target=worker) for _ in range(200)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(successes) == 50
    assert gov.snapshot().used[Resource.LLM_CALLS] == 50


@settings(max_examples=100, deadline=None)
@given(st.lists(st.tuples(st.integers(0, 400), st.booleans()), max_size=30))
def test_committed_usage_never_exceeds_limit_when_actual_equals_reserved(
    ops: list[tuple[int, bool]],
) -> None:
    gov = BudgetGovernor(limits(tokens=1000), clock=FixedClock(START))
    for amount, commit in ops:
        reservation = gov.try_reserve(Resource.TOKENS, amount)
        if reservation is None:
            continue
        reservation.commit() if commit else reservation.release()
        snap = gov.snapshot()
        assert snap.used[Resource.TOKENS] <= 1000
        assert snap.reserved[Resource.TOKENS] == 0
        assert snap.overrun[Resource.TOKENS] == 0


def test_config_profiles_yaml_matches_code_defaults(repo_root: Path) -> None:
    loaded = load_profiles(repo_root / "config" / "profiles.yaml")
    assert loaded == PROFILES
    assert profile_limits("standard", loaded) == PROFILES["standard"]


def test_load_profiles_rejects_invalid_inputs(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_profiles(tmp_path / "missing.yaml")

    bad_yaml = tmp_path / "bad.yaml"
    bad_yaml.write_text("profiles: [1, 2", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_profiles(bad_yaml)

    unknown_key = tmp_path / "unknown.yaml"
    unknown_key.write_text(
        "version: '1.0'\nextra: 1\nprofiles:\n  p:\n"
        "    max_llm_calls: 1\n    max_tokens: 1\n    max_tool_calls: 1\n"
        "    max_depth: 1\n    max_duration_s: 1\n    max_parallel: 1\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError):
        load_profiles(unknown_key)

    bool_field = tmp_path / "bool.yaml"
    bool_field.write_text(
        "profiles:\n  p:\n"
        "    max_llm_calls: true\n    max_tokens: 1\n    max_tool_calls: 1\n"
        "    max_depth: 1\n    max_duration_s: 1\n    max_parallel: 1\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError):
        load_profiles(bool_field)

    with pytest.raises(ConfigError):
        profile_limits("nonexistent")
