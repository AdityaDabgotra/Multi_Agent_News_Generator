"""Pacer, resolvers, errors and configuration of the fetch gateway."""

import asyncio
from pathlib import Path

import pytest
from pydantic import ValidationError

from meridian.core.errors import ConfigError
from meridian.tools.fetch_gateway import (
    FetchBlocked,
    FetchConfig,
    FetchError,
    FetchHttpError,
    FetchTransportError,
    Pacer,
    StaticResolver,
    SystemResolver,
    load_fetch_config,
)

REPO = Path(__file__).resolve().parents[3]


class FakeTime:
    def __init__(self) -> None:
        self.now = 100.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def test_pacer_spaces_requests_to_the_same_host() -> None:
    clock = FakeTime()
    pacer = Pacer(monotonic=clock.monotonic, sleep=clock.sleep)

    async def scenario() -> list[float]:
        return [await pacer.wait("a.example", 2.0) for _ in range(3)]

    assert asyncio.run(scenario()) == [0.0, 2.0, 2.0]
    assert clock.sleeps == [2.0, 2.0]


def test_pacer_does_not_delay_other_hosts_or_requests_after_the_interval() -> None:
    clock = FakeTime()
    pacer = Pacer(monotonic=clock.monotonic, sleep=clock.sleep)

    async def scenario() -> None:
        await pacer.wait("a.example", 2.0)
        assert await pacer.wait("b.example", 2.0) == 0.0
        clock.now += 5.0
        assert await pacer.wait("a.example", 2.0) == 0.0

    asyncio.run(scenario())
    assert clock.sleeps == []


def test_pacer_reserves_slots_for_concurrent_callers() -> None:
    clock = FakeTime()

    async def yielding_sleep(
        seconds: float,
    ) -> None:  # time stands still: all callers arrive at once
        await asyncio.sleep(0)

    pacer = Pacer(monotonic=clock.monotonic, sleep=yielding_sleep)

    async def scenario() -> list[float]:
        return list(await asyncio.gather(*(pacer.wait("a.example", 1.0) for _ in range(4))))

    assert sorted(asyncio.run(scenario())) == [0.0, 1.0, 2.0, 3.0]


def test_pacer_with_zero_interval_never_waits() -> None:
    clock = FakeTime()
    pacer = Pacer(monotonic=clock.monotonic, sleep=clock.sleep)

    async def scenario() -> None:
        for _ in range(5):
            assert await pacer.wait("a.example", 0.0) == 0.0

    asyncio.run(scenario())
    assert clock.sleeps == []


def test_static_resolver_answers_records_calls_and_fails_for_unknown_hosts() -> None:
    resolver = StaticResolver({"a.example": ["93.184.216.34"]})
    assert asyncio.run(resolver.resolve("a.example", 443)) == ["93.184.216.34"]
    with pytest.raises(FetchTransportError) as caught:
        asyncio.run(resolver.resolve("nope.example", 443))
    assert caught.value.code == "dns_failed" and caught.value.retryable
    assert resolver.calls == ["a.example", "nope.example"]


def test_static_resolver_can_change_its_answer_between_calls() -> None:
    resolver = StaticResolver(lambda host, n: ["93.184.216.34"] if n == 1 else ["127.0.0.1"])
    assert asyncio.run(resolver.resolve("a.example", 80)) == ["93.184.216.34"]
    assert asyncio.run(resolver.resolve("a.example", 80)) == ["127.0.0.1"]


def test_system_resolver_resolves_localhost_without_the_network() -> None:
    addresses = asyncio.run(SystemResolver().resolve("localhost", 80))
    assert addresses and all(a in ("127.0.0.1", "::1") for a in addresses)


def test_error_classes_carry_code_retryability_and_status() -> None:
    blocked = FetchBlocked("robots_disallowed", "no")
    assert (
        isinstance(blocked, FetchError)
        and not blocked.retryable
        and "robots_disallowed" in str(blocked)
    )
    assert FetchTransportError("timeout", "slow").retryable
    http = FetchHttpError("http_error", "x", retryable=True, status=503, retry_after_s=7.0)
    assert (http.status, http.retry_after_s, http.retryable) == (503, 7.0, True)


def test_default_config_is_valid_and_conservative() -> None:
    config = FetchConfig()
    assert config.respect_robots and config.block_https_downgrade
    assert config.max_bytes == 5 * 1024 * 1024 and config.max_redirects == 5
    assert config.allowed_ports == (80, 443) and "image/png" not in config.allowed_content_types


@pytest.mark.parametrize(
    "bad",
    [
        {"unknown_key": 1},
        {"max_bytes": 10},
        {"max_redirects": 99},
        {"total_timeout_s": 0},
        {"allowed_content_types": []},
        {"user_agent": ""},
        {"user_agent": "Bot\r\nX-Injected: 1"},
        {"user_agent": "Bötchen"},
        {"default_min_interval_s": -1},
    ],
)
def test_invalid_config_is_rejected(bad: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        FetchConfig.model_validate(bad)


def test_content_types_are_lowercased() -> None:
    assert FetchConfig(allowed_content_types=("Text/HTML",)).allowed_content_types == ("text/html",)


def test_shipped_tools_yaml_loads_and_equals_the_defaults() -> None:
    assert load_fetch_config(REPO / "config" / "tools.yaml") == FetchConfig()


def test_load_fetch_config_reports_problems_as_config_errors(tmp_path: Path) -> None:
    missing = tmp_path / "missing.yaml"
    with pytest.raises(ConfigError):
        load_fetch_config(missing)
    broken = tmp_path / "broken.yaml"
    broken.write_text("fetch: [unclosed", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_fetch_config(broken)
    unknown = tmp_path / "unknown.yaml"
    unknown.write_text("fetch:\n  max_byts: 5\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="max_byts"):
        load_fetch_config(unknown)
    wrong_shape = tmp_path / "shape.yaml"
    wrong_shape.write_text("- a\n- b\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_fetch_config(wrong_shape)
    empty = tmp_path / "empty.yaml"
    empty.write_text("", encoding="utf-8")
    assert load_fetch_config(empty) == FetchConfig()
