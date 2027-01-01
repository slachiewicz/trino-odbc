#!/usr/bin/env python3
"""Tests for spec_lint.py and upstream_drift.py: python3 -m unittest discover tools"""

import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import spec_lint  # noqa: E402
import upstream_drift  # noqa: E402

SPEC = """# Spec

Status: draft 3, 2027-01-01.

## 3. Functional

| ID | Requirement |
|---|---|
| F-1 | First. UTF-16 is not an ID. |
| F-2 | Second, see F-1 and §7. |

- **O-1** Handles: a bullet-defined requirement.

**C-1** Core: a paragraph-defined requirement.

## 5. Tests

## 7. Cut

Stays: F-1..F-2, C-1. Goes: O-1.

## 8. Sources

## 9. Gap analysis: drv v1.0

Evidence `drv:src/a.rs:2`.
"""
LOCK = {"drv": ("https://example.invalid/drv.git", "v1.0", "0" * 40, "-")}
README = "Draft 3, 2027-01-01."
LOCK_ASSETS = {"stackable-odbc-trino": ("https://example.invalid/drv.git", "v1.0", "0" * 40, "-")}


class LintTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.up = pathlib.Path(self.tmp.name)
        (self.up / "drv" / ".git").mkdir(parents=True)
        (self.up / "drv" / "src").mkdir()
        (self.up / "drv" / "src" / "a.rs").write_text("one\ntwo\n")

    def tearDown(self):
        self.tmp.cleanup()

    def lint(self, spec=SPEC, lock=LOCK, readme=README, strict=True):
        return spec_lint.lint(spec, lock, readme, self.up, strict)[0]

    def test_clean_spec_passes(self):
        self.assertEqual(self.lint(), [])

    def test_duplicate_definition(self):
        errors = self.lint(SPEC.replace("| F-2 | Second", "| F-1 | Second"))
        self.assertTrue(any("already defined" in e for e in errors), errors)

    def test_undefined_reference(self):
        errors = self.lint(SPEC.replace("see F-1", "see F-9"))
        self.assertTrue(any("F-9 is referenced but not defined" in e for e in errors), errors)

    def test_id_missing_from_cut(self):
        errors = self.lint(SPEC.replace(" Goes: O-1.", ""))
        self.assertTrue(any("O-1 is in neither list" in e for e in errors), errors)
        errors = self.lint(SPEC.replace("F-1..F-2, C-1.", "F-1..F-2."))
        self.assertTrue(any("C-1 is in neither list" in e for e in errors), errors)

    def test_unknown_section(self):
        errors = self.lint(SPEC.replace("§7", "§6"))
        self.assertTrue(any("§6 does not exist" in e for e in errors), errors)

    def test_ragged_table(self):
        errors = self.lint(SPEC.replace("| F-1 | First.", "| F-1 | extra | First."))
        self.assertTrue(any("table row has 3 cells" in e for e in errors), errors)

    def test_pipe_in_code_span_is_not_a_cell(self):
        self.assertEqual(self.lint(SPEC.replace("First.", "First `a | b`.")), [])

    def test_evidence_line_out_of_range(self):
        errors = self.lint(SPEC.replace("a.rs:2", "a.rs:3"))
        self.assertTrue(any("has 2 lines" in e for e in errors), errors)

    def test_evidence_missing_file(self):
        errors = self.lint(SPEC.replace("src/a.rs", "src/b.rs"))
        self.assertTrue(any("does not exist" in e for e in errors), errors)

    def test_unfetched_upstream_is_an_error_only_when_strict(self):
        empty = pathlib.Path(self.tmp.name) / "none"
        errors, notes = spec_lint.lint(SPEC, LOCK, README, empty, False)
        self.assertEqual(errors, [])
        self.assertEqual(len(notes), 1)
        errors, _ = spec_lint.lint(SPEC, LOCK, README, empty, True)
        self.assertEqual(len(errors), 1)

    def test_heading_must_name_the_pinned_ref(self):
        errors = self.lint(lock={"drv": LOCK["drv"][:1] + ("v2.0",) + LOCK["drv"][2:]})
        self.assertTrue(any("upstreams.lock pins v2.0" in e for e in errors), errors)

    def test_readme_status_must_match(self):
        errors = self.lint(readme="Draft 2, 2026-09-18.")
        self.assertTrue(any("README.md: status" in e for e in errors), errors)


    def test_smoke_assets_must_follow_the_pins(self):
        sha = "a" * 64
        good = f"driver https://example.invalid/releases/download/v1.0/drv.zip {sha}\n"
        self.assertEqual(spec_lint.check_assets(good, LOCK_ASSETS), [])
        stale = good.replace("/v1.0/", "/v0.9/")
        self.assertTrue(any("not the v1.0 release" in e for e in spec_lint.check_assets(stale, LOCK_ASSETS)))
        self.assertTrue(any("expected 'name url sha256'" in e
                            for e in spec_lint.check_assets("driver https://x/y nothex\n", LOCK_ASSETS)))


    def test_cited_smoke_checks_must_exist(self):
        sources = """run.record("row-count", "S-4")\nRecord 'open' 'W-1'\nRecord "column-$name" 'M-6'"""
        self.assertEqual(spec_lint.check_smoke(["x; smoke `row-count`, `open-32`, `column-*` | Small"], sources), [])
        errors = spec_lint.check_smoke(["smoke `row-count`, `row-cont`"], sources)
        self.assertEqual(len(errors), 1)
        self.assertIn("`row-cont`", errors[0])
        for bad in ("smoke `*`", "smoke `agrees`", "smoke `row-count-64`", "smoke `row-count` and `nope`"):
            self.assertEqual(len(spec_lint.check_smoke([bad], sources + "\nx = 'agrees'")), 1, bad)

    def test_a_family_of_python_checks_can_be_cited(self):
        sources = """FOLDS = [\n    ("top", 1),\n]\nx = "other"\nrun.record("connector-fold-" + name, "P-2")"""
        self.assertEqual(spec_lint.check_smoke(["smoke `connector-fold-*`, `connector-fold-top`"], sources), [])
        for bad in ("smoke `connector-fold-tpo`", "smoke `connector-fold-other`", "smoke `connector-*`", "smoke `connector-fold-`"):
            self.assertEqual(len(spec_lint.check_smoke([bad], sources)), 1, bad)


class DriftTest(unittest.TestCase):
    def test_newest_ignores_prereleases_and_orders_numerically(self):
        self.assertEqual(upstream_drift.newest(["v0.9.0", "v0.10.0", "v0.11.0-rc1"]), "v0.10.0")
        self.assertEqual(upstream_drift.newest(["99", "100", "trino-5"]), "100")
        self.assertIsNone(upstream_drift.newest(["nightly"]))


if __name__ == "__main__":
    unittest.main()
