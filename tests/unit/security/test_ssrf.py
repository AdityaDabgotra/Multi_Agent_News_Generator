"""SSRF guard: URL and address policy (blueprint 12.1, NFR-SEC-01). Pure logic, no network."""

import ipaddress

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from meridian.security import (
    BlockReason,
    UrlBlocked,
    UrlPolicy,
    blocked_address_reason,
    validate_resolved,
    validate_url,
)


def reason_of(url: str, policy: UrlPolicy | None = None) -> BlockReason:
    with pytest.raises(UrlBlocked) as caught:
        validate_url(url, policy)
    return caught.value.reason


# ---------------------------------------------------------------- hostile URLs (the SSRF suite)

HOSTILE_URLS = [
    # private, loopback and metadata addresses
    ("http://127.0.0.1/", BlockReason.PRIVATE_ADDRESS),
    ("http://127.255.255.254/", BlockReason.PRIVATE_ADDRESS),
    ("http://10.0.0.5/admin", BlockReason.PRIVATE_ADDRESS),
    ("http://172.16.0.1/", BlockReason.PRIVATE_ADDRESS),
    ("http://192.168.0.1/", BlockReason.PRIVATE_ADDRESS),
    ("http://0.0.0.0/", BlockReason.PRIVATE_ADDRESS),
    (
        "http://169.254.169.254/latest/meta-data/iam/security-credentials/",
        BlockReason.PRIVATE_ADDRESS,
    ),
    ("http://169.254.170.2/v2/credentials", BlockReason.PRIVATE_ADDRESS),
    ("http://100.64.0.1/", BlockReason.PRIVATE_ADDRESS),  # carrier-grade NAT
    ("http://[::1]/", BlockReason.PRIVATE_ADDRESS),
    ("http://[fe80::1]/", BlockReason.PRIVATE_ADDRESS),
    ("http://[fd00:ec2::254]/latest/meta-data/", BlockReason.PRIVATE_ADDRESS),
    ("http://[::]/", BlockReason.PRIVATE_ADDRESS),
    # IPv6 forms that embed a blocked IPv4 address
    ("http://[::ffff:127.0.0.1]/", BlockReason.PRIVATE_ADDRESS),
    ("http://[::ffff:169.254.169.254]/", BlockReason.PRIVATE_ADDRESS),
    ("http://[::ffff:7f00:1]/", BlockReason.PRIVATE_ADDRESS),
    ("http://[64:ff9b::a00:1]/", BlockReason.PRIVATE_ADDRESS),  # NAT64 of 10.0.0.1
    ("http://[2002:7f00:1::]/", BlockReason.PRIVATE_ADDRESS),  # 6to4 of 127.0.0.1
    ("http://[::127.0.0.1]/", BlockReason.PRIVATE_ADDRESS),  # deprecated IPv4-compatible
    # numeric hosts the OS resolver accepts but ipaddress does not
    ("http://2130706433/", BlockReason.AMBIGUOUS_IP_FORM),  # decimal 127.0.0.1
    ("http://0x7f000001/", BlockReason.AMBIGUOUS_IP_FORM),
    ("http://0x7f.0.0.1/", BlockReason.AMBIGUOUS_IP_FORM),
    ("http://0177.0.0.1/", BlockReason.AMBIGUOUS_IP_FORM),  # octal
    ("http://127.1/", BlockReason.AMBIGUOUS_IP_FORM),
    ("http://127.0.1/", BlockReason.AMBIGUOUS_IP_FORM),
    ("http://3232235777/", BlockReason.AMBIGUOUS_IP_FORM),  # decimal 192.168.1.1
    # local and internal names
    ("http://localhost/", BlockReason.HOST_DENIED),
    ("http://LOCALHOST./", BlockReason.HOST_DENIED),
    ("http://api.localhost/", BlockReason.HOST_DENIED),
    ("http://printer.local/", BlockReason.HOST_DENIED),
    ("http://db.internal/", BlockReason.HOST_DENIED),
    ("http://metadata.google.internal/computeMetadata/v1/", BlockReason.HOST_DENIED),
    ("http://nas.home.arpa/", BlockReason.HOST_DENIED),
    ("http://intranet/", BlockReason.HOST_DENIED),  # single label
    ("http://fileserver/", BlockReason.HOST_DENIED),  # single label, no special suffix
    ("http://wiki/", BlockReason.HOST_DENIED),
    ("http://build.corp/", BlockReason.HOST_DENIED),
    # schemes
    ("file:///etc/passwd", BlockReason.SCHEME_NOT_ALLOWED),
    ("ftp://example.com/x", BlockReason.SCHEME_NOT_ALLOWED),
    ("gopher://example.com:6379/_INFO", BlockReason.SCHEME_NOT_ALLOWED),
    ("data:text/html,<script>alert(1)</script>", BlockReason.SCHEME_NOT_ALLOWED),
    ("javascript:alert(1)", BlockReason.SCHEME_NOT_ALLOWED),
    ("dict://example.com/", BlockReason.SCHEME_NOT_ALLOWED),
    # credentials and authority tricks
    ("https://user:pass@example.com/", BlockReason.CREDENTIALS_IN_URL),
    ("https://example.com@evil.com/", BlockReason.CREDENTIALS_IN_URL),
    ("https://example.com%40evil.com/", BlockReason.BAD_HOST),
    ("http://127.0.0.1#@example.com/", BlockReason.PRIVATE_ADDRESS),
    # ports
    ("http://example.com:22/", BlockReason.PORT_NOT_ALLOWED),
    ("https://example.com:6379/", BlockReason.PORT_NOT_ALLOWED),
    ("http://example.com:8080/", BlockReason.PORT_NOT_ALLOWED),
    # malformed
    ("", BlockReason.BAD_URL),
    ("   ", BlockReason.BAD_URL),
    ("http://exa mple.com/", BlockReason.BAD_URL),
    ("http://example.com/\r\nHost: evil.com", BlockReason.BAD_URL),
    ("http://example.com\\@evil.com/", BlockReason.BAD_URL),
    ("http://example.com/\x00", BlockReason.BAD_URL),
    ("http://", BlockReason.BAD_HOST),
    ("http:///etc/passwd", BlockReason.BAD_HOST),
    ("https://exa%6dple.com/", BlockReason.BAD_HOST),
    ("http://[fe80::1%25eth0]/", BlockReason.BAD_HOST),
    ("http://[::1/", BlockReason.BAD_URL),
    ("http://-bad-.example.com/", BlockReason.BAD_HOST),
    ("http://exa_mple.com/", BlockReason.BAD_HOST),
    ("http://example..com/", BlockReason.BAD_HOST),
    ("http://" + "a" * 64 + ".com/", BlockReason.BAD_HOST),
    ("http://example.com/" + "a" * 3000, BlockReason.BAD_URL),
    ("http://example.com:99999/", BlockReason.BAD_URL),
    ("//example.com/path", BlockReason.SCHEME_NOT_ALLOWED),  # no scheme
    ("example.com/path", BlockReason.SCHEME_NOT_ALLOWED),
]


@pytest.mark.parametrize(("url", "expected"), HOSTILE_URLS, ids=[u[:60] for u, _ in HOSTILE_URLS])
def test_hostile_url_is_blocked_with_the_right_reason(url: str, expected: BlockReason) -> None:
    assert reason_of(url) is expected


@pytest.mark.parametrize(
    ("url", "normalized"),
    [
        ("https://example.com/a?b=1#frag", "https://example.com/a?b=1"),
        ("HTTPS://EXAMPLE.COM./x", "https://example.com/x"),
        ("http://example.com", "http://example.com/"),
        ("http://example.com:80/x", "http://example.com/x"),
        ("https://example.com:443/x", "https://example.com/x"),
        ("https://bücher.example/", "https://xn--bcher-kva.example/"),
        ("http://93.184.216.34/x", "http://93.184.216.34/x"),
        (
            "http://[2606:2800:220:1:248:1893:25c8:1946]/x",
            "http://[2606:2800:220:1:248:1893:25c8:1946]/x",
        ),
        (
            "https://news.example.co.uk/a/b.html?x=1&y=2",
            "https://news.example.co.uk/a/b.html?x=1&y=2",
        ),
    ],
)
def test_legitimate_urls_pass_and_are_normalized(url: str, normalized: str) -> None:
    assert validate_url(url).url == normalized


def test_checked_url_exposes_origin_host_port_and_path() -> None:
    checked = validate_url("https://News.Example.com:443/a/b?q=1")
    assert (checked.scheme, checked.host, checked.port) == ("https", "news.example.com", 443)
    assert checked.path_and_query == "/a/b?q=1"
    assert checked.origin == "https://news.example.com"
    assert validate_url("http://[2606:4700:4700::1111]/").origin == "http://[2606:4700:4700::1111]"


def test_a_custom_policy_can_allow_other_ports_and_schemes_only_on_request() -> None:
    assert reason_of("http://example.com:8080/") is BlockReason.PORT_NOT_ALLOWED
    assert validate_url("http://example.com:8080/", UrlPolicy(allowed_ports=(8080,))).port == 8080
    assert reason_of("http://example.com/", UrlPolicy(allowed_schemes=("https",))) is (
        BlockReason.SCHEME_NOT_ALLOWED
    )


def test_domain_allow_list_matches_exact_and_subdomains_only() -> None:
    policy = UrlPolicy(allowed_domains=("example.com",))
    assert validate_url("https://example.com/x", policy).host == "example.com"
    assert validate_url("https://news.example.com/x", policy).host == "news.example.com"
    assert reason_of("https://badexample.com/", policy) is BlockReason.HOST_NOT_ALLOWED
    assert reason_of("https://example.com.evil.com/", policy) is BlockReason.HOST_NOT_ALLOWED


def test_extra_denied_networks_apply_to_literals() -> None:
    policy = UrlPolicy(extra_denied_networks=("93.184.216.0/24",))
    assert reason_of("http://93.184.216.34/", policy) is BlockReason.PRIVATE_ADDRESS


# ---------------------------------------------------------------- address classification

BLOCKED_ADDRESSES = [
    "0.0.0.0", "127.0.0.1", "127.8.8.8", "10.0.0.1", "10.255.255.255", "172.16.0.1",
    "172.31.255.255", "192.168.1.1", "169.254.169.254", "169.254.170.2", "100.64.0.1",
    "100.127.255.255", "192.0.0.1", "192.0.2.1", "198.18.0.1", "198.51.100.7", "203.0.113.9",
    "224.0.0.1", "239.255.255.255", "240.0.0.1", "255.255.255.255",
    "::", "::1", "fe80::1", "fc00::1", "fd12:3456::1", "fd00:ec2::254", "ff02::1",
    "::ffff:127.0.0.1", "::ffff:10.0.0.1", "::ffff:169.254.169.254", "2002:a00:1::",
    "::ffff:8.8.8.8", "::8.8.8.8",
    "64:ff9b::a00:1", "64:ff9b::7f00:1", "64:ff9b:1::1", "2001:db8::1",
    "2001:0:a00:1:8000:0:0:1",  # Teredo whose server is 10.0.0.1
]  # fmt: skip
ALLOWED_ADDRESSES = [
    "8.8.8.8", "1.1.1.1", "93.184.216.34", "151.101.1.69", "172.32.0.1", "100.128.0.1",
    "2606:4700:4700::1111", "2001:4860:4860::8888", "2a00:1450:4001:81b::200e",
    "64:ff9b::808:808", "2002:808:808::",
]  # fmt: skip


@pytest.mark.parametrize("address", BLOCKED_ADDRESSES)
def test_non_public_addresses_are_blocked(address: str) -> None:
    assert blocked_address_reason(ipaddress.ip_address(address)) is not None


@pytest.mark.parametrize("address", ALLOWED_ADDRESSES)
def test_public_addresses_are_allowed(address: str) -> None:
    assert blocked_address_reason(ipaddress.ip_address(address)) is None


@given(st.ip_addresses(v=4))
def test_every_non_global_ipv4_is_blocked_and_only_multicast_is_stricter(
    ip: ipaddress.IPv4Address,
) -> None:
    blocked = blocked_address_reason(ip) is not None
    if not ip.is_global:
        assert blocked
    elif blocked:
        assert ip.is_multicast  # globally flagged by Python, but never a fetch target


@given(st.ip_addresses(v=4))
def test_ipv4_mapped_ipv6_is_always_blocked(ip: ipaddress.IPv4Address) -> None:
    assert blocked_address_reason(ipaddress.IPv6Address(f"::ffff:{ip}")) is not None


@given(st.ip_addresses(v=4))
def test_nat64_and_6to4_wrappers_cannot_launder_a_blocked_ipv4(ip: ipaddress.IPv4Address) -> None:
    if blocked_address_reason(ip) is None:
        return
    nat64 = ipaddress.IPv6Address(b"\x00\x64\xff\x9b" + bytes(8) + ip.packed)
    sixtofour = ipaddress.IPv6Address(b"\x20\x02" + ip.packed + bytes(10))
    assert blocked_address_reason(nat64) is not None
    assert blocked_address_reason(sixtofour) is not None


@given(st.integers(min_value=0, max_value=2**32 - 1))
def test_no_decimal_hex_or_octal_spelling_of_any_ipv4_is_ever_accepted(n: int) -> None:
    for spelling in (str(n), hex(n), f"0{n:o}"):
        with pytest.raises(UrlBlocked):
            validate_url(f"http://{spelling}/")


@given(st.ip_addresses(v=4))
def test_every_dotted_quad_is_accepted_only_if_public(ip: ipaddress.IPv4Address) -> None:
    try:
        checked = validate_url(f"http://{ip}/")
    except UrlBlocked:
        assert (not ip.is_global) or ip.is_multicast
    else:
        assert ip.is_global and checked.ip_literal == ip


# ---------------------------------------------------------------- DNS answer validation


def test_resolved_set_is_blocked_if_any_address_is_private() -> None:
    """An attacker can publish one public and one private A record for the same name."""
    with pytest.raises(UrlBlocked) as caught:
        validate_resolved("evil.example", ["93.184.216.34", "10.0.0.5"])
    assert caught.value.reason is BlockReason.PRIVATE_ADDRESS and "10.0.0.5" in caught.value.detail


def test_resolved_public_set_is_returned_parsed_and_in_order() -> None:
    result = validate_resolved("a.example", ["93.184.216.34", "2606:4700:4700::1111"])
    assert [str(ip) for ip in result] == ["93.184.216.34", "2606:4700:4700::1111"]


@pytest.mark.parametrize("answers", [[], ["not-an-ip"], ["999.1.1.1"]])
def test_empty_or_garbage_dns_answers_are_blocked(answers: list[str]) -> None:
    with pytest.raises(UrlBlocked) as caught:
        validate_resolved("a.example", answers)
    assert caught.value.reason in (BlockReason.NO_ADDRESS, BlockReason.BAD_HOST)


def test_scope_ids_in_dns_answers_are_ignored_for_classification() -> None:
    with pytest.raises(UrlBlocked):
        validate_resolved("a.example", ["fe80::1%eth0"])


# ---------------------------------------------------------------- fuzzing


@settings(max_examples=300)
@given(st.text(max_size=120))
def test_validate_url_only_ever_raises_url_blocked(text: str) -> None:
    try:
        checked = validate_url(text)
    except UrlBlocked:
        return
    assert checked.scheme in ("http", "https")
    assert "@" not in checked.url.split("/")[2]
    assert checked.host == checked.host.lower()


@settings(max_examples=300)
@given(
    st.sampled_from(["http", "https", "HTTP", "ftp", "file"]),
    st.text(alphabet="abcdefXYZ0123456789.-:[]%@\\ ", max_size=40),
    st.text(alphabet="/abc?=&%#", max_size=20),
)
def test_authority_fuzz_never_yields_a_private_literal(
    scheme: str, authority: str, tail: str
) -> None:
    try:
        checked = validate_url(f"{scheme}://{authority}{tail}")
    except UrlBlocked:
        return
    if checked.ip_literal is not None:
        assert blocked_address_reason(checked.ip_literal) is None


@pytest.mark.parametrize("address", ["::ffff:8.8.8.8", "::ffff:93.184.216.34", "::ffff:808:808"])
def test_ipv4_mapped_addresses_are_blocked_by_an_explicit_rule_on_every_python_version(
    address: str,
) -> None:
    """Python 3.12 and 3.13 classify these differently; our rule must not depend on that."""
    reason = blocked_address_reason(ipaddress.ip_address(address))
    assert reason is not None and "IPv4-mapped" in reason


def test_ipv6_wrappers_of_public_ipv4_are_judged_by_the_embedded_address_only() -> None:
    assert blocked_address_reason(ipaddress.ip_address("64:ff9b::808:808")) is None
    assert blocked_address_reason(ipaddress.ip_address("2002:808:808::")) is None
    assert "10.0.0.1" in (blocked_address_reason(ipaddress.ip_address("64:ff9b::a00:1")) or "")
