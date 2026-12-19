"""Contact details typed by a person are validated before they reach a mail link."""

import pytest
from pydantic import ValidationError

from meridian.agents.a18_pitcher import mailto_uri
from meridian.agents.a18_pitcher.schemas import PublisherProfile


def profile(**kw: object) -> PublisherProfile:
    base = {"publisher_id": "p", "name": "n", "desk": "d", "tone": "t"}
    return PublisherProfile(**{**base, **kw})  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "email",
    [
        "a@b.com?bcc=x@y.z",
        "a@b.com&cc=x@y.z",
        "a@b.com\r\nBcc: x@y.z",
        "a b@c.com",
        "no-at-sign",
        '"a"@b.com',
    ],
)
def test_an_email_that_could_add_mail_headers_is_refused(email: str) -> None:
    with pytest.raises(ValidationError):
        profile(submission_email=email)


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "data:text/html,x",
        "ftp://x.example/",
        "https://",
        "https://a.example/ b",
        "//x.example",
    ],
)
def test_only_plain_web_links_are_accepted(url: str) -> None:
    with pytest.raises(ValidationError):
        profile(portal_url=url)
    with pytest.raises(ValidationError):
        profile(webhook_url=url)


def test_ordinary_details_still_work() -> None:
    p = profile(
        submission_email="desk@meridian-wire.example",
        portal_url="https://portal.example/submit?x=1",
    )
    assert (
        mailto_uri(p.submission_email, "S", "B")
        == "mailto:desk@meridian-wire.example?subject=S&body=B"
    )
