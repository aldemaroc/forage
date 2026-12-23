"""Tests for extract.fake_ip_ranges (issue #25): Fake-IP DNS support.

A local transparent proxy (Mihomo/Clash/Surge/sing-box fake-ip) answers DNS
for public names with synthetic addresses such as 198.18.0.26. Those are not
real internal hosts, but Python classifies 198.18.0.0/15 as private, so the
default SSRF policy refused them unless the operator broadly enabled
allow_private_targets. fake_ip_ranges is the narrow, explicit alternative.

The always-blocked floor (cloud metadata, loopback, link-local, real LAN,
CGNAT, catch-all declarations) must hold even when fake_ip_ranges is set.
"""

import unittest
from unittest.mock import patch

from app.netguard import block_reason


FAKE_RANGE = ["198.18.0.0/15"]


class FakeIpAllowedTest(unittest.TestCase):
    def test_declared_fake_ip_literal_allowed_by_default_policy(self):
        for url in (
            "http://198.18.0.26/",
            "http://198.18.8.37/",
            "https://198.19.255.254/path",
        ):
            with self.subTest(url=url):
                self.assertIsNone(
                    block_reason(url, allow_private=False, fake_ip_ranges=FAKE_RANGE)
                )

    def test_fake_ip_blocked_without_declaration(self):
        # Secure default: no fake_ip_ranges means the benchmark range stays
        # blocked exactly as before the feature existed.
        self.assertEqual(
            block_reason("http://198.18.0.26/", allow_private=False),
            "private address",
        )
        self.assertEqual(
            block_reason("http://198.18.0.26/", allow_private=False, fake_ip_ranges=[]),
            "private address",
        )

    def test_public_hostname_resolving_to_fake_ip_allowed(self):
        with patch("app.netguard._resolve", return_value=["198.18.0.26"]):
            self.assertIsNone(
                block_reason(
                    "http://github.com/",
                    allow_private=False,
                    fake_ip_ranges=FAKE_RANGE,
                )
            )
        # Without the declaration the same DNS answer is refused.
        with patch("app.netguard._resolve", return_value=["198.18.0.26"]):
            self.assertEqual(
                block_reason("http://github.com/", allow_private=False),
                "private address",
            )


class FakeIpFloorTest(unittest.TestCase):
    def test_metadata_always_blocked_with_fake_range(self):
        urls = (
            "http://169.254.169.254/latest/meta-data/",
            "http://100.100.100.200/latest/meta-data/",
            "http://[fd00:ec2::254]/latest/meta-data/",
            "http://[::ffff:169.254.169.254]/latest/meta-data/",
            "http://metadata.google.internal/computeMetadata/v1/",
        )
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(
                    block_reason(
                        url, allow_private=False, fake_ip_ranges=FAKE_RANGE
                    ),
                    "cloud metadata endpoint",
                )

    def test_loopback_linklocal_lan_cgnat_still_blocked(self):
        cases = {
            "http://127.0.0.1/": "loopback address",
            "http://169.254.169.254/": "cloud metadata endpoint",
            "http://10.0.0.1/": "private address",
            "http://192.168.1.1/": "private address",
            "http://100.64.0.1/": None,  # CGNAT: non-public verdict, version-dependent wording
        }
        for url, expected in cases.items():
            with self.subTest(url=url):
                reason = block_reason(
                    url, allow_private=False, fake_ip_ranges=FAKE_RANGE
                )
                self.assertIsNotNone(reason, f"{url} should stay blocked")
                if expected is not None:
                    self.assertEqual(reason, expected)

    def test_catch_all_declaration_does_not_punch_holes(self):
        # 0.0.0.0/0 overlaps the undeclarable LAN/loopback nets and is dropped;
        # it must not turn into a global allowlist.
        self.assertEqual(
            block_reason(
                "http://198.18.0.26/",
                allow_private=False,
                fake_ip_ranges=["0.0.0.0/0"],
            ),
            "private address",
        )
        self.assertEqual(
            block_reason(
                "http://127.0.0.1/",
                allow_private=False,
                fake_ip_ranges=["0.0.0.0/0"],
            ),
            "loopback address",
        )

    def test_undeclarable_and_invalid_entries_dropped_but_valid_kept(self):
        # Mix of: valid fake block, unparseable CIDR, and a loopback declaration
        # that overlaps the always-blocked floor. Only 198.18.0.0/15 survives.
        ranges = ["198.18.0.0/15", "not-a-cidr", "127.0.0.0/8"]
        self.assertIsNone(
            block_reason(
                "http://198.18.0.26/", allow_private=False, fake_ip_ranges=ranges
            )
        )
        self.assertEqual(
            block_reason(
                "http://127.0.0.1/", allow_private=False, fake_ip_ranges=ranges
            ),
            "loopback address",
        )

    def test_mixed_dns_answer_fails_closed(self):
        # One fake-ip answer plus one real LAN answer: every answer is checked,
        # so the private address refuses the whole name.
        with patch(
            "app.netguard._resolve",
            return_value=["198.18.0.26", "10.0.0.5"],
        ):
            self.assertEqual(
                block_reason(
                    "http://mixed.example/",
                    allow_private=False,
                    fake_ip_ranges=FAKE_RANGE,
                ),
                "private address",
            )

    def test_dns_metadata_answer_blocked_through_fake_range(self):
        with patch("app.netguard._resolve", return_value=["::ffff:169.254.169.254"]):
            self.assertEqual(
                block_reason(
                    "http://meta.example/",
                    allow_private=False,
                    fake_ip_ranges=FAKE_RANGE,
                ),
                "cloud metadata endpoint",
            )


if __name__ == "__main__":
    unittest.main()
