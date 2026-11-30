"""Model access layer: router, adapters, structured-output handling.

May import only ``schemas`` and ``core``. Real network adapters are added in a later step.
"""

from meridian.models.adapters import (
    FakeAdapter,
    ModelAdapter,
    RecordingAdapter,
    ReplayAdapter,
    ReplayMiss,
    request_fingerprint,
)
from meridian.models.circuit import CircuitBreaker, CircuitState
from meridian.models.errors import (
    OutputParseError,
    ProviderBadRequest,
    ProviderError,
    ProviderRateLimited,
    ProviderTimeout,
    ProviderUnavailable,
    RouterError,
)
from meridian.models.json_output import (
    describe_validation_errors,
    extract_json_text,
    parse_structured,
)
from meridian.models.retry import RetryPolicy, backoff_delay
from meridian.models.router import ModelRouter, RouterResult, estimate_tokens, repair_prompt
from meridian.models.types import CompletionRequest, Message, ModelRef, RawCompletion, RoleRoute

__all__ = [
    "CircuitBreaker",
    "CircuitState",
    "CompletionRequest",
    "FakeAdapter",
    "Message",
    "ModelAdapter",
    "ModelRef",
    "ModelRouter",
    "OutputParseError",
    "ProviderBadRequest",
    "ProviderError",
    "ProviderRateLimited",
    "ProviderTimeout",
    "ProviderUnavailable",
    "RawCompletion",
    "RecordingAdapter",
    "ReplayAdapter",
    "ReplayMiss",
    "RetryPolicy",
    "RoleRoute",
    "RouterError",
    "RouterResult",
    "backoff_delay",
    "describe_validation_errors",
    "estimate_tokens",
    "extract_json_text",
    "parse_structured",
    "repair_prompt",
    "request_fingerprint",
]
