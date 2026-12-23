"""Regression tests for the cloud metadata target policy in app.netguard.

IPv4-mapped IPv6 addresses (``::ffff:169.254.169.254``) must hit the same
metadata block as their embedded IPv4, including when the address comes from
DNS and when private targets are otherwise allowed.
"""

import unittest
from unittest.mock import patch

from app.netguard import block_reason


# Direct metadata addresses plus every mapped/expanded representation from
# the report. All of them must be refused even when private targets are
# allowed; the first three are the pre-existing controls.
METADATA_URLS = (
    "http://169.254.169.254/latest/meta-data/",
    "http://100.100.100.200/latest/meta-data/",
    "http://[fd00:ec2::254]/latest/meta-data/",
    "http://[::ffff:169.254.169.254]/latest/meta-data/",
    "http://[::ffff:a9fe:a9fe]/latest/meta-data/",
    "http://[0:0:0:0:0:ffff:169.254.169.254]/latest/meta-data/",
    "http://[::ffff:100.100.100.200]/latest/meta-data/",
)


class NetguardMetadataTest(unittest.TestCase):
    def test_mapped_metadata_blocked_when_private_allowed(self):
        for url in METADATA_URLS:
            with self.subTest(url=url):
                self.assertEqual(
                    block_reason(url, allow_private=True),
                    "cloud metadata endpoint",
                )

    def test_mapped_metadata_blocked_by_default(self):
        # The default configuration (allow_private=False) must also refuse the
        # mapped forms, even when the reason is the generic address range.
        for url in METADATA_URLS:
            with self.subTest(url=url):
                self.assertIsNotNone(block_reason(url, allow_private=False))

    def test_dns_ipv4_mapped_metadata_blocked_when_private_allowed(self):
        with patch(
            "app.netguard._resolve",
            return_value=["::ffff:169.254.169.254"],
        ):
            self.assertEqual(
                block_reason(
                    "http://meta.example/latest/meta-data/",
                    allow_private=True,
                ),
                "cloud metadata endpoint",
            )

    def test_mapped_private_target_still_allowed_when_private_allowed(self):
        # Unwrapping must not turn an allowed private target into a block.
        self.assertIsNone(
            block_reason("http://[::ffff:10.0.0.1]/", allow_private=True)
        )
        self.assertIsNone(block_reason("http://10.0.0.1/", allow_private=True))


if __name__ == "__main__":
    unittest.main()
