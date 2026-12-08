# ruff: noqa: E501  (long literals in this test module)
import unicodedata

import pytest

from meridian.evidence import locate_quote, normalize_text, sha256_text, verify_quote

TEXT = "Intro line.\nThe Committee decided to raise the target\nrate by 25 basis points.\nEnd."


def test_verify_exact_match() -> None:
    excerpt = "The Committee decided"
    start = TEXT.index(excerpt)
    result = verify_quote(TEXT, excerpt, start, start + len(excerpt))
    assert result.ok


def test_verify_rejects_paraphrase() -> None:
    result = verify_quote(TEXT, "The committee decided", 12, 33)  # lowercase c
    assert not result.ok


def test_verify_rejects_wrong_offsets_and_out_of_range() -> None:
    assert not verify_quote(TEXT, "The Committee decided", 0, 21).ok
    assert not verify_quote(TEXT, "x", -1, 3).ok
    assert not verify_quote(TEXT, "x", 5, 5).ok
    assert not verify_quote(TEXT, "x", 5, len(TEXT) + 10).ok


def test_verify_rejects_empty_excerpt() -> None:
    assert not verify_quote(TEXT, "   ", 0, 3).ok


def test_verify_nfc_normalization_only() -> None:
    composed = "caf\u00e9 reopened"
    decomposed = unicodedata.normalize("NFD", composed)
    assert composed != decomposed
    assert verify_quote(composed, decomposed[:5], 0, 4).ok is True


def test_locate_exact() -> None:
    span = locate_quote(TEXT, "decided to raise")
    assert span is not None
    assert TEXT[span[0] : span[1]] == "decided to raise"


def test_locate_whitespace_flexible_returns_original_offsets() -> None:
    span = locate_quote(TEXT, "raise the target rate by 25 basis points")  # newline in snapshot
    assert span is not None
    assert TEXT[span[0] : span[1]] == "raise the target\nrate by 25 basis points"


def test_locate_missing_and_empty() -> None:
    assert locate_quote(TEXT, "central bank cut rates") is None
    assert locate_quote(TEXT, "   ") is None


def test_locate_does_not_match_different_words() -> None:
    assert locate_quote(TEXT, "raise the target rates by 25") is None


def test_sha256_is_stable_and_hex() -> None:
    digest = sha256_text("abc")
    assert digest == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert len(digest) == 64


def test_normalize_text_is_nfc() -> None:
    assert normalize_text(unicodedata.normalize("NFD", "é")) == "é"


@pytest.mark.parametrize("excerpt", ["Committee", "basis points"])
def test_locate_then_verify_roundtrip(excerpt: str) -> None:
    span = locate_quote(TEXT, excerpt)
    assert span is not None
    assert verify_quote(TEXT, excerpt, *span).ok


ARTICLE = (
    "The Northern Reserve Bank raised its benchmark interest rate by 25 basis points on Tuesday, "
    "according to a statement. Inflation reached 4.1 percent in October, the ministry said. "
    'The governor told reporters, "We acted decisively." The committee will meet again.\n'
    "A second paragraph starts here and says something else entirely."
)


def test_sentence_spans_split_on_punctuation_quotes_and_newlines() -> None:
    from meridian.evidence import sentence_spans

    pieces = [ARTICLE[a:b] for a, b in sentence_spans(ARTICLE)]
    assert pieces == [
        "The Northern Reserve Bank raised its benchmark interest rate by 25 basis points on "
        "Tuesday, according to a statement.",
        "Inflation reached 4.1 percent in October, the ministry said.",
        'The governor told reporters, "We acted decisively."',
        "The committee will meet again.",
        "A second paragraph starts here and says something else entirely.",
    ]


def test_sentence_spans_are_trimmed_and_cover_real_text() -> None:
    from meridian.evidence import sentence_spans

    text = "  Leading space.   Two   spaces.\n\n  Third one here.  "
    for start, end in sentence_spans(text):
        assert text[start:end] == text[start:end].strip() and end > start
    assert sentence_spans("") == [] and sentence_spans("   \n  ") == []


def test_paraphrased_quote_is_anchored_to_the_real_sentence() -> None:
    from meridian.evidence import anchor_to_sentence

    quote = "Northern Reserve Bank raised the benchmark interest rate by 25 basis points Tuesday"
    span = anchor_to_sentence(ARTICLE, quote)
    assert span is not None
    assert ARTICLE[span[0] : span[1]].startswith("The Northern Reserve Bank raised its benchmark")
    assert ARTICLE[span[0] : span[1]].endswith("statement.")


def test_invented_quotes_do_not_anchor() -> None:
    from meridian.evidence import anchor_to_sentence

    assert anchor_to_sentence(ARTICLE, "The president resigned yesterday after a scandal") is None
    # words scattered across different sentences must not combine into a match
    assert anchor_to_sentence(ARTICLE, "bank inflation governor committee second paragraph") is None


def test_short_quotes_never_anchor() -> None:
    from meridian.evidence import anchor_to_sentence

    # all three words occur in one sentence, but 3 distinct words is too little to judge
    assert anchor_to_sentence(ARTICLE, "committee will meet") is None
    assert anchor_to_sentence(ARTICLE, "committee will meet again") is not None  # 4 words: allowed


def test_best_sentence_wins_and_threshold_is_respected() -> None:
    from meridian.evidence import anchor_to_sentence

    quote = "Inflation reached 4.2 percent in October according to the ministry"
    strict = anchor_to_sentence(ARTICLE, quote, min_overlap=0.95)
    loose = anchor_to_sentence(ARTICLE, quote, min_overlap=0.7)
    assert strict is None
    assert loose is not None and ARTICLE[loose[0] : loose[1]].startswith("Inflation reached 4.1")


def test_anchor_is_case_and_punctuation_insensitive() -> None:
    from meridian.evidence import anchor_to_sentence

    span = anchor_to_sentence(ARTICLE, "THE COMMITTEE WILL MEET AGAIN!!")
    assert span is not None and ARTICLE[span[0] : span[1]] == "The committee will meet again."


CURLY = (
    "The bank\u2019s governor told reporters, \u201cWe acted decisively \u2013 for stability.\u201d"
)


@pytest.mark.parametrize(
    "excerpt",
    [
        "The bank's governor told reporters",  # straight apostrophe vs typographic
        '"We acted decisively - for stability."',  # straight quotes and hyphen vs typographic
        "bank\u2019s governor",  # exact typographic form still matches
    ],
)
def test_locate_tolerates_typographic_quote_differences(excerpt: str) -> None:
    span = locate_quote(CURLY, excerpt)
    assert span is not None
    assert span[1] - span[0] == len(excerpt)  # 1:1 folding keeps lengths and offsets valid


def test_typographic_match_returns_verbatim_article_text_not_the_model_variant() -> None:
    span = locate_quote(CURLY, "The bank's governor")
    assert span is not None and CURLY[span[0] : span[1]] == "The bank\u2019s governor"


def test_typographic_fold_still_combines_with_whitespace_flexibility() -> None:
    text = "He said:\u00a0\u201cwe\nwill act\u201d"
    span = locate_quote(text, '"we will act"')
    assert span is not None and text[span[0] : span[1]] == "\u201cwe\nwill act\u201d"


def test_typographic_fold_does_not_make_different_words_match() -> None:
    assert locate_quote(CURLY, "The bank's governor told journalists") is None


def test_verify_quote_stays_strict_about_typography() -> None:
    start = CURLY.index("bank")
    assert not verify_quote(CURLY, "bank's", start, start + 6).ok
    assert verify_quote(CURLY, "bank\u2019s", start, start + 6).ok


# ---------------------------------------------------------------- describe_mismatch (diagnostic)

from hypothesis import given  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

from meridian.evidence import describe_mismatch  # noqa: E402

STORED = (
    "PM Modi praised DMK for \u201cplacing Tamil Nadu \u2019s interests above political "
    "differences\u201d, even as he launched a sharp attack on Congress. The committee will meet again in December."
)


def test_a_stray_space_inside_the_page_text_is_pinpointed() -> None:
    """An artifact seen in a real extraction: a space inside "Tamil Nadu \u2019s"."""
    report = describe_mismatch(STORED, "placing Tamil Nadu's interests above political differences")
    assert report is not None and report.matched_words == report.excerpt_words == 8
    assert len(report.differences) == 1 and "Nadu \u2019s" in report.differences[0]
    assert "Nadu's" in report.differences[0]


def test_a_changed_word_is_pinpointed_in_context() -> None:
    report = describe_mismatch(STORED, "launched a fierce attack on Congress")
    assert report is not None and report.matched_words == 5 and report.longest_run == 3
    assert len(report.differences) == 1
    assert "sharp" in report.differences[0] and "fierce" in report.differences[0]
    assert "launched a sharp attack on Congress" in report.window


def test_extra_words_in_the_quote_are_reported() -> None:
    report = describe_mismatch(
        STORED, "The committee will meet again in December, with more details"
    )
    assert report is not None and report.matched_words == 7 and report.excerpt_words == 10
    assert any("with more details" in d for d in report.differences)


def test_text_that_is_not_there_has_no_closest_match() -> None:
    report = describe_mismatch(STORED, "zebra giraffe antelope")
    assert (
        report is not None
        and report.matched_words == 0
        and report.window == ""
        and report.differences == ()
    )


def test_a_quote_without_words_has_no_report() -> None:
    assert describe_mismatch(STORED, "") is None and describe_mismatch(STORED, "  ... !!! ") is None


def test_an_exactly_present_quote_reports_no_differences() -> None:
    report = describe_mismatch(STORED, "even as he launched a sharp attack on Congress")
    assert report is not None and report.differences == () and report.matched_words == 9


def test_scattered_common_words_do_not_widen_the_region() -> None:
    text = (
        "the cat sat on the mat. "
        + "filler words repeat here and there " * 40
        + "the dog ran to the park."
    )
    report = describe_mismatch(text, "the dog ran to the lake")
    assert report is not None and "park" in report.window and "cat" not in report.window


def test_differences_are_capped_and_nearby_ones_are_merged() -> None:
    stored = "one two three four five six seven eight nine ten eleven twelve"
    quote = "one 2 three 4 five 6 seven 8 nine 10 eleven 12"
    report = describe_mismatch(stored, quote)
    assert report is not None and 1 <= len(report.differences) <= 8


@given(st.text(max_size=300), st.text(max_size=80))
def test_describe_mismatch_never_raises(text: str, excerpt: str) -> None:
    report = describe_mismatch(text, excerpt)
    assert report is None or 0 <= report.matched_words <= report.excerpt_words


@pytest.mark.parametrize(
    ("variant", "plain"),
    [
        ("l\u00b4ordre", "l'ordre"),
        ("it`s", "it's"),
        ("5\u2032 tall", "5' tall"),
        ("a \u2033b\u2033", 'a "b"'),
    ],
)
def test_more_apostrophe_lookalikes_are_tolerated_by_locate_quote(variant: str, plain: str) -> None:
    span = locate_quote(f"Some text: {variant} and more.", plain)
    assert span is not None and span[1] - span[0] == len(plain)


def test_more_than_the_cap_of_separate_differences_are_truncated() -> None:
    stored = " ".join(f"unchangedwordnumber{i} varying{i}" for i in range(12))
    quote = " ".join(f"unchangedwordnumber{i} different{i}" for i in range(12))
    report = describe_mismatch(stored, quote)
    assert report is not None and len(report.differences) == 8


def test_the_region_follows_the_best_passage_not_scattered_common_words() -> None:
    text = (
        "the cat sat on the mat. "
        + "filler words repeat here and there " * 40
        + "the dog ran to the park."
    )
    report = describe_mismatch(text, "the mat then the dog ran to the lake")
    assert report is not None and report.longest_run == 5
    assert "park" in report.window and "cat" not in report.window


def test_typographic_variants_alone_are_not_reported_as_differences() -> None:
    report = describe_mismatch(
        "the country\u2019s course and \u201cquoted\u201d text",
        'the country\'s course and "quoted" text',
    )
    assert (
        report is not None
        and report.differences == ()
        and report.matched_words == report.excerpt_words
    )


# --- Step 5.3.3: real-page findings (owner's run, 2026-12-07) --------------------------------------
# The texts below are SYNTHETIC reconstructions of what the owner's `try_snapshot get` printed for
# "Stored text there": the failures were differences in quotation marks and one changed word.

TOI_STORED = (
    "PM Modi praised DMK. \u201cWe have longstanding political and ideological differences with "
    "DMK. But when the interest of the nation and Tamil Nadu arose, they came forward to support "
    "these (delimitation and women reservation) bills. I appreciate their decision,\u201d Modi said "
    "at a public meeting organised by BJP in Thiruparankundram. He accused Congress of attacks."
)
TOI_TYPED = (
    "'We have longstanding political and ideological differences with DMK. But when the interest "
    "of the nation and Tamil Nadu arose, they came forward to support these (delimitation and "
    "women reservation) bills. I appreciate their decision,' Modi said at a public meeting "
    "organised by BJP in Thiruparankundram."
)
HINDU_STORED = (
    "\u201cIt is time to pull the emergency brake,\u201d Mr. Eisenkot said. \u201cWe must halt this "
    "decline and change the country\u2019s course,\u201d he said. \u201cWe have no choice.\u201d"
)


def test_a_sentence_typed_with_straight_quotes_is_located_in_curly_quoted_text() -> None:
    """The Times of India case: ' where the page has the pair of curly double quotes."""
    from meridian.evidence import locate_quote

    span = locate_quote(TOI_STORED, TOI_TYPED)
    assert span is not None
    found = TOI_STORED[span[0] : span[1]]
    assert found.startswith("\u201cWe have longstanding") and found.endswith("Thiruparankundram.")
    assert "decision,\u201d Modi said" in found  # verbatim article characters, not the typed ones


def test_wrapping_quotation_marks_and_end_punctuation_are_trimmed_not_the_words() -> None:
    from meridian.evidence import locate_quote

    span = locate_quote(
        HINDU_STORED, '"We must halt this decline and change the country\'s course."'
    )
    assert span is not None
    assert (
        HINDU_STORED[span[0] : span[1]]
        == "We must halt this decline and change the country\u2019s course"
    )


def test_a_changed_word_is_still_not_located_whatever_the_quote_marks() -> None:
    """The Hindu case: the user typed 'decision' where the page says 'decline'."""
    from meridian.evidence import locate_quote

    assert (
        locate_quote(HINDU_STORED, "We must halt this decision and change the country's course")
        is None
    )
    assert (
        locate_quote(HINDU_STORED, '"We must halt this decision and change the country\'s course."')
        is None
    )


def test_a_quote_mark_missing_inside_the_excerpt_is_not_ignored() -> None:
    """Only the EDGES are relaxed: an interior difference (here the closing mark) must still match."""
    from meridian.evidence import locate_quote

    interior_dropped = TOI_TYPED.replace("decision,'", "decision,")
    assert locate_quote(TOI_STORED, interior_dropped) is None


def test_edge_trimming_never_accepts_a_single_remaining_word() -> None:
    from meridian.evidence import locate_quote

    assert locate_quote("He said Yes. Then he left.", '"Yes."') is None
    assert locate_quote("He said Yes. Then he left.", "Yes.") is not None  # plain exact match


def test_trailing_full_stop_of_a_correct_quote_is_not_reported_as_a_difference() -> None:
    """The owner's run printed 'parankundram' vs 'parankundram.' although the page has the full stop."""
    report = describe_mismatch(TOI_STORED, TOI_TYPED.replace("decision,'", "decision!,'"))
    assert report is not None
    joined = " | ".join(report.differences)
    assert "Thiruparankundram." not in joined  # the final full stop is in the stored text
    assert "decision!" in joined  # the real difference is still reported


def test_a_quote_mark_that_differs_at_the_start_is_reported() -> None:
    report = describe_mismatch(HINDU_STORED, "'We must halt this decision and change")
    assert report is not None
    assert any("decline" in d and "decision" in d for d in report.differences)
    assert any("'We" in d for d in report.differences)  # the typed opening mark is not in the page


def test_a_quote_ending_exactly_with_the_stored_punctuation_has_no_edge_difference() -> None:
    report = describe_mismatch(
        HINDU_STORED, "We must halt this decline and change the country's course,\""
    )
    assert report is not None and report.differences == ()
