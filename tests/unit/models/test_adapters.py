import asyncio
from pathlib import Path

import pytest

from meridian.models import (
    CompletionRequest,
    FakeAdapter,
    Message,
    ProviderUnavailable,
    RecordingAdapter,
    ReplayAdapter,
    ReplayMiss,
    request_fingerprint,
)


def req(text: str = "hello", model_id: str = "m1") -> CompletionRequest:
    return CompletionRequest(messages=(Message("user", text),), model_id=model_id)


def test_fake_adapter_plays_script_in_order() -> None:
    adapter = FakeAdapter(["one", ProviderUnavailable("down"), lambda r: f"echo:{r.model_id}"])
    first = asyncio.run(adapter.complete(req()))
    assert first.text == "one" and first.tokens_in >= 1 and first.tokens_out >= 1
    with pytest.raises(ProviderUnavailable):
        asyncio.run(adapter.complete(req()))
    assert asyncio.run(adapter.complete(req(model_id="zz"))).text == "echo:zz"
    assert len(adapter.calls) == 3 and adapter.remaining == 0


def test_fake_adapter_callable_can_return_exception() -> None:
    adapter = FakeAdapter([lambda r: ProviderUnavailable("late failure")])
    with pytest.raises(ProviderUnavailable):
        asyncio.run(adapter.complete(req()))


def test_fake_adapter_flags_unexpected_extra_calls() -> None:
    adapter = FakeAdapter(["only"])
    asyncio.run(adapter.complete(req()))
    with pytest.raises(RuntimeError):
        asyncio.run(adapter.complete(req()))


def test_fingerprint_is_stable_and_sensitive() -> None:
    assert request_fingerprint(req("a")) == request_fingerprint(req("a"))
    assert request_fingerprint(req("a")) != request_fingerprint(req("b"))
    assert request_fingerprint(req("a")) != request_fingerprint(req("a", model_id="m2"))


def test_record_then_replay_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "golden.jsonl"
    recorder = RecordingAdapter(FakeAdapter(['{"ok": true}', "second"]), path)
    first = asyncio.run(recorder.complete(req("q1")))
    asyncio.run(recorder.complete(req("q2")))
    replay = ReplayAdapter(path)
    again = asyncio.run(replay.complete(req("q1")))
    assert again.text == first.text == '{"ok": true}'
    assert asyncio.run(replay.complete(req("q2"))).text == "second"


def test_replay_miss_is_a_non_retryable_provider_error(tmp_path: Path) -> None:
    path = tmp_path / "golden.jsonl"
    path.write_text("", encoding="utf-8")
    with pytest.raises(ReplayMiss) as info:
        asyncio.run(ReplayAdapter(path).complete(req("unknown")))
    assert info.value.retryable is False
    assert info.value.counts_against_breaker is False
