"""A05 Evidence Analyst."""

from pathlib import Path

from meridian.agents.a05_evidence_analyst.agent import EvidenceAnalystAgent
from meridian.agents.a05_evidence_analyst.guards import (
    GuardResult,
    apply_guards,
    cap_directness,
    hedge_markers,
    stance_from_facts,
    ungrounded_day_names,
)
from meridian.agents.a05_evidence_analyst.schemas import (
    AnalyzedPassage,
    ContextReply,
    EvidenceAnalysisInput,
    EvidenceAnalysisOutput,
    FactCheck,
    PassageRef,
    StanceReply,
)

PROMPTS_DIR = Path(__file__).parent / "prompts"

__all__ = [
    "PROMPTS_DIR",
    "AnalyzedPassage",
    "ContextReply",
    "EvidenceAnalysisInput",
    "EvidenceAnalysisOutput",
    "EvidenceAnalystAgent",
    "FactCheck",
    "GuardResult",
    "PassageRef",
    "StanceReply",
    "apply_guards",
    "cap_directness",
    "hedge_markers",
    "stance_from_facts",
    "ungrounded_day_names",
]
