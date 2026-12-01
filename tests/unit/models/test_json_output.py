import pytest
from pydantic import BaseModel, ValidationError

from meridian.models import (
    OutputParseError,
    describe_validation_errors,
    extract_json_text,
    parse_structured,
)


class Answer(BaseModel):
    answer: str
    score: int


def test_plain_json() -> None:
    assert extract_json_text('{"a": 1}') == '{"a": 1}'


def test_code_fenced_json() -> None:
    text = 'Here you go:\n```json\n{"answer": "x", "score": 2}\n```\nHope that helps!'
    assert parse_structured(text, Answer) == Answer(answer="x", score=2)


def test_prose_before_and_after() -> None:
    text = 'Sure! {"answer": "yes", "score": 3} Let me know if you need more.'
    assert parse_structured(text, Answer).score == 3


def test_braces_inside_strings_do_not_confuse_the_scanner() -> None:
    text = '{"answer": "use { and } and \\" carefully", "score": 1}'
    assert parse_structured(text, Answer).answer == 'use { and } and " carefully'


def test_array_output() -> None:
    assert extract_json_text('prefix [1, 2, {"a": [3]}] suffix') == '[1, 2, {"a": [3]}]'


def test_skips_unbalanced_start_and_finds_later_object() -> None:
    assert extract_json_text('oops { not closed ... then {"a": 2}') == '{"a": 2}'


def test_no_json_raises_parse_error() -> None:
    with pytest.raises(OutputParseError):
        extract_json_text("I am sorry, I cannot do that.")


def test_malformed_json_raises_parse_error() -> None:
    with pytest.raises(OutputParseError):
        parse_structured('{"answer": "x", "score": }', Answer)


def test_wrong_shape_raises_validation_error() -> None:
    with pytest.raises(ValidationError):
        parse_structured('{"answer": "x", "score": "many"}', Answer)


def test_describe_validation_errors_is_short_and_readable() -> None:
    with pytest.raises(ValidationError) as info:
        parse_structured('{"score": "many"}', Answer)
    text = describe_validation_errors(info.value)
    assert "answer" in text and "score" in text
    assert len(text.splitlines()) == 2
    assert describe_validation_errors(OutputParseError("bad")) == "bad"


def test_describe_limits_number_of_lines() -> None:
    class Many(BaseModel):
        a: int
        b: int
        c: int

    with pytest.raises(ValidationError) as info:
        Many.model_validate({})
    text = describe_validation_errors(info.value, limit=2)
    assert "and 1 more" in text


def test_reasoning_block_is_ignored_even_if_it_contains_json() -> None:
    text = (
        '<think>maybe {"answer": "WRONG", "score": 0} hmm</think>\n{"answer": "right", "score": 4}'
    )
    assert parse_structured(text, Answer) == Answer(answer="right", score=4)


def test_reasoning_block_case_insensitive_and_multiline() -> None:
    text = '<THINK>\nline one\nline two\n</THINK>{"answer": "x", "score": 1}'
    assert parse_structured(text, Answer).score == 1


def test_unterminated_reasoning_block_means_no_answer() -> None:
    from meridian.models import strip_reasoning

    assert strip_reasoning('<think>still thinking {"a": 1}') == ""
    with pytest.raises(OutputParseError):
        extract_json_text('<think>cut off by max tokens {"answer": "x", "score": 1}')


def test_text_without_reasoning_is_untouched() -> None:
    from meridian.models import strip_reasoning

    assert strip_reasoning('{"a": 1}') == '{"a": 1}'
