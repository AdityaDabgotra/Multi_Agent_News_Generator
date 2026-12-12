# ruff: noqa: E501
"""Attribution patterns. SYNTHETIC sentences."""

import pytest

from meridian.evidence.attribution import (
    cited_outlets,
    outlet_of_domain,
    paragraph_of,
    shared_speaker,
    speaker_of,
)


@pytest.mark.parametrize(
    ("passage", "outlet"),
    [
        ("The vote is on Monday, according to the Times of Israel.", "Times of Israel"),
        ("Vale told CNN he would resign.", "CNN"),
        ("Reuters first reported the decision.", "Reuters"),
        ("The plan was reported by Haaretz.", "Haaretz"),
    ],
)
def test_a_named_source_is_found(passage: str, outlet: str) -> None:
    assert cited_outlets("", [passage]) == {outlet}


def test_a_wire_dateline_counts_and_a_mere_mention_does_not() -> None:
    assert cited_outlets("ORU (AP) - Vale resigned.", []) == {"Associated Press"}
    assert cited_outlets("", ["Vale criticised Reuters and the BBC for their coverage."]) == set()


@pytest.mark.parametrize(
    ("quote", "speaker"),
    [
        ("Gadi Vale said Sunday he had formed a cabinet.", "Vale"),
        ("Gadi Vale, the centrist leader, announced Sunday that he had one.", "Vale"),
        ("The talks are over, according to Mira Oru.", "Oru"),
        ("He said the talks were over.", None),
        ("The cabinet was sworn in.", None),
        ("Vale said yes and Oru said no.", None),
    ],
)
def test_the_speaker_is_named_only_when_it_is_clear(quote: str, speaker: str | None) -> None:
    assert speaker_of(quote) == speaker


def test_outlet_domains_and_paragraphs() -> None:
    assert outlet_of_domain("www.reuters.com") == "Reuters"
    assert outlet_of_domain("notreuters.com") is None
    assert paragraph_of("One.\nTwo said this.\nThree.", "said this") == "Two said this."
    assert paragraph_of("One.", "absent") == "absent"


@pytest.mark.parametrize(
    ("quotes", "speaker"),
    [
        (["Gadi Vale informed President Oru that he had formed a cabinet."], "Vale"),
        (
            ["Leader Vale says he has one.", "Vale made the announcement late, saying little."],
            "Vale",
        ),
        (["Vale says he has one.", "Vale was sworn in by the assembly."], None),
        (["Vale says he has one.", "The announcement came late."], None),
        (["Vale says he has one.", "Oru said it is true."], None),
        ([], None),
    ],
)
def test_all_quotes_of_a_page_must_rest_on_the_same_statement(
    quotes: list[str], speaker: str | None
) -> None:
    assert shared_speaker(quotes) == speaker
