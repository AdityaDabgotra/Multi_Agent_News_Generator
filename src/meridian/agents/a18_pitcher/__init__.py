"""A18 Publisher Pitch Agent."""

from pathlib import Path

from meridian.agents.a18_pitcher.agent import (
    PublisherPitchAgent,
    mailto_uri,
    render_pitch_markdown,
)
from meridian.agents.a18_pitcher.schemas import (
    NewsPitch,
    PitchInput,
    PitchOutput,
    PublisherProfile,
    PublishersCatalog,
    RawPitch,
    default_publishers,
    load_publishers,
)

PROMPTS_DIR = Path(__file__).parent / "prompts"

__all__ = [
    "PROMPTS_DIR",
    "NewsPitch",
    "PitchInput",
    "PitchOutput",
    "PublisherPitchAgent",
    "PublisherProfile",
    "PublishersCatalog",
    "RawPitch",
    "default_publishers",
    "load_publishers",
    "mailto_uri",
    "render_pitch_markdown",
]
