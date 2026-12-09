"""Config loading tolerates keys and sections it does not know (issue #22).

A config file written for a newer image than the one running (or a typo)
used to abort startup with ``TypeError: unexpected keyword argument``. The
loader now ignores the unknown key, applies the built-in default and warns,
so a mismatched examples/config pair never stops the service.
"""

import io
import logging
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import yaml

from app.config import ForageConfig, load_config, _main

CONFIG = """
server:
  port: 4000
  max_inflight: 64        # unknown to an older image, known here
  not_a_real_key: 1
cache:
  search:
    ttl: 120
    bogus: true
search:
  engines: [google]
  made_up: 3
extract:
  domain_overrides:
    example.com:
      full_text: true
      unknown_override_key: x
browser:
  search:
    retries: 1
    nonexistent: 2
auth:
  enabled: false
  extra: 1
metrics:
  enabled: true
totally_unknown_section:
  a: 1
"""


class UnknownKeyToleranceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "config.yaml"
        self.path.write_text(CONFIG, encoding="utf-8")

    def test_unknown_keys_are_ignored_and_known_ones_apply(self):
        with self.assertLogs("app.config", level="WARNING") as logs:
            config = load_config(str(self.path))
        self.assertEqual(config.server.port, 4000)
        self.assertEqual(config.cache.search.ttl, 120)
        self.assertEqual(config.search.engines, ("google",))
        self.assertEqual(config.browser.search.retries, 1)
        self.assertTrue(config.extract.domain_overrides[0].full_text)
        joined = "\n".join(logs.output)
        for key in ("server.not_a_real_key", "cache.search.bogus", "search.made_up",
                    "browser.search.nonexistent", "auth.extra", "totally_unknown_section"):
            self.assertIn(key, joined)
        self.assertIn("domain_overrides[example.com]", joined)

    def test_unknown_key_falls_back_to_the_builtin_default(self):
        path = Path(self.tmp.name) / "partial.yaml"
        path.write_text("server:\n  max_inflight: 8\n  futuristic_knob: true\n", encoding="utf-8")
        with self.assertLogs("app.config", level="WARNING"):
            config = load_config(str(path))
        self.assertEqual(config.server.max_inflight, 8)
        self.assertEqual(config.cache.extract.ttl, 3600)  # built-in default, untouched

    def test_bad_section_type_still_fails_loudly(self):
        path = Path(self.tmp.name) / "broken.yaml"
        path.write_text("server: [1, 2]\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            load_config(str(path))


class EffectiveConfigDumpTest(unittest.TestCase):
    def test_to_dict_round_trips_through_the_loader(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "config.yaml"
        path.write_text(CONFIG, encoding="utf-8")
        with self.assertLogs("app.config", level="WARNING"):
            first = load_config(str(path))
        dumped = first.to_dict()
        self.assertNotIn("source_path", dumped)
        self.assertEqual(list(dumped["extract"]["domain_overrides"]), ["example.com"])
        again_path = Path(tmp.name) / "again.yaml"
        again_path.write_text(yaml.safe_dump(dumped, sort_keys=False), encoding="utf-8")
        second = load_config(str(again_path))
        self.assertEqual(ForageConfig.to_dict(first), ForageConfig.to_dict(second))

    def test_cli_prints_yaml_including_defaults(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "config.yaml"
        path.write_text("server:\n  port: 4000\n", encoding="utf-8")
        out = io.StringIO()
        with redirect_stdout(out):
            code = _main(["--path", str(path)])
        self.assertEqual(code, 0)
        dumped = yaml.safe_load(out.getvalue())
        self.assertEqual(dumped["server"]["port"], 4000)
        self.assertEqual(dumped["browser"]["engine"], "scrapling")
        self.assertIn("metrics", dumped)


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    unittest.main()
