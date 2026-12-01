"""Model access layer: router, adapters, structured-output handling.

May import only ``schemas`` and ``core``. Real network adapters are added in a later step.
"""

from meridian.models.adapters import (
    FakeAdapter,
    ModelAdapter,
    OllamaAdapter,
    OpenAICompatibleAdapter,
    RecordingAdapter,
    ReplayAdapter,
    ReplayMiss,
    request_fingerprint,
)
from meridian.models.circuit import CircuitBreaker, CircuitState
from meridian.models.config import (
    ModelsConfig,
    RouterBundle,
    build_router,
    load_models_config,
)
from meridian.models.errors import (
    OutputParseError,
    ProviderAuthError,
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
    strip_reasoning,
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
    "ModelsConfig",
    "OllamaAdapter",
    "OpenAICompatibleAdapter",
    "OutputParseError",
    "ProviderAuthError",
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
    "RouterBundle",
    "RouterError",
    "RouterResult",
    "backoff_delay",
    "build_router",
    "describe_validation_errors",
    "estimate_tokens",
    "extract_json_text",
    "load_models_config",
    "parse_structured",
    "repair_prompt",
    "request_fingerprint",
    "strip_reasoning",
]
