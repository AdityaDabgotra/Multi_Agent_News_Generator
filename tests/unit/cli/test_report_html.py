"""The HTML report. SYNTHETIC data."""

from datetime import date

from meridian.cli.report_html import CheckedClaim, Quote, render_report

HOSTILE = '<script>alert("x")</script>'


def test_every_outside_text_is_escaped_and_only_web_addresses_are_links() -> None:
    claim = CheckedClaim(
        HOSTILE,
        label="contradicted",
        rule="R3",
        refute=2,
        quotes=(
            Quote("Refutes", HOSTILE, HOSTILE, "javascript:alert(1)"),
            Quote("Refutes", "a.example", "No.", 'https://a.example/?q="><img>'),
        ),
        missing=(HOSTILE,),
        timing=HOSTILE,
    )
    page = render_report(HOSTILE, date(2026, 12, 9), [claim], [(HOSTILE, "over_limit")])
    assert "<script" not in page and "<img>" not in page
    assert 'href="javascript' not in page
    assert 'href="https://a.example/?q=&quot;&gt;&lt;img&gt;"' in page
    assert "Contradicted" in page and "over the claim limit" in page


def test_a_claim_that_was_not_researched_says_why() -> None:
    page = render_report(
        "story.txt", date(2026, 12, 9), [CheckedClaim("A claim.", note="Broke.")], []
    )
    assert "Broke." in page and "independent sources" not in page and "Not checked" not in page
