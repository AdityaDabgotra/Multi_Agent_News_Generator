"""Input/output models for A03. LLM-facing models tolerate extra keys (models add fields)."""

from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from meridian.agents.a03_claim_extractor.impact import ImpactPolicy
from meridian.schemas import Claim, ClaimType, MeridianModel


class RawClaim(BaseModel):
    """One claim as the model returns it (before deterministic post-checks)."""

    model_config = ConfigDict(extra="ignore")

    text: str
    original_quote: str
    claim_type: ClaimType
    check_worthiness: float = Field(ge=0, le=1)
    verifiable: bool
    non_verifiable_reason: str | None = None
    needs_context: bool = False
    reference_period_start: str | None = None
    reference_period_end: str | None = None


class ExtractedClaims(BaseModel):
    model_config = ConfigDict(extra="ignore")

    claims: list[RawClaim] = Field(max_length=100)


class ClaimExtractionInput(MeridianModel):
    article_id: UUID
    article_text: str = Field(min_length=1)
    article_date: AwareDatetime
    source_url: str | None = None
    focus: str = Field(default="", max_length=600)
    max_claims: int = Field(default=20, ge=1, le=100)
    prompt_version: int | None = Field(default=None, ge=1)  # None = newest registered version
    impact_policy: ImpactPolicy | None = None


class DroppedClaim(MeridianModel):
    """A model-proposed claim that failed a post-check (kept for debugging, clipped)."""

    reason: str
    text: str
    quote: str
    detail: str = ""  # reason-specific extra, e.g. the numbers that were not in the quote


class ReanchoredClaim(MeridianModel):
    """A kept claim whose quote was not an exact copy (what the model wrote vs. what we matched)."""

    text: str
    model_quote: str
    anchored_to: str


class ClaimExtractionOutput(MeridianModel):
    claims: list[Claim]
    dropped: dict[str, int] = Field(default_factory=dict)  # reason -> count
    dropped_details: list[DroppedClaim] = Field(default_factory=list)
    reanchored: int = 0  # kept claims whose quote was not an exact copy (anchored to a sentence)
    reanchored_details: list[ReanchoredClaim] = Field(default_factory=list)
