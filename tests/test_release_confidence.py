#!/usr/bin/env python3
"""Tests for release_confidence.py — run with: python -m unittest discover -s tests -v"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CLI_DIR = os.path.dirname(HERE)
sys.path.insert(0, CLI_DIR)

import release_confidence as rc  # noqa: E402

CLEAN = {
    "meta": {"name": "Clean", "version": "1.0.0", "planned_release": "2026-01-10", "owner": "Ada"},
    "scope": {"frozen": True, "exceptions": 0},
    "quality": {"test_pass_rate": 0.99, "critical_tests_passing": True, "known_defects": 0},
    "security": {"review_done": True, "dependency_scan_clean": True, "secrets_scan_clean": True},
    "operations": {"rollback_documented": True, "rollback_tested": True,
                   "monitoring_dashboards": True, "alerts_configured": True,
                   "runbook_link": "https://example.com/runbook"},
    "comms": {"release_notes_ready": True, "support_briefed": True, "stakeholders_notified": True},
    "people": {"release_captain_assigned": True, "oncall_confirmed": True, "change_approver": "Ada"},
    "data": {"migrations": 0},
    "blockers": [],
    "risks": [],
    "features": [],
}


def run(manifest, strict=False):
    findings = rc.evaluate(manifest, strict=strict)
    return findings, rc.summarize(manifest, findings, strict=strict)


def rules_of(findings):
    return {f.rule for f in findings}


class TestCleanRelease(unittest.TestCase):
    def test_clean_release_is_go(self):
        findings, summary = run(CLEAN)
        self.assertEqual(summary["verdict"], "GO")
        self.assertEqual(summary["score"], 100)
        self.assertEqual(findings, [])

    def test_empty_manifest_does_not_crash(self):
        findings, summary = run({})
        self.assertIsInstance(findings, list)
        self.assertEqual(summary["release"]["name"], "Unnamed release")
        self.assertIn(summary["verdict"], ("GO", "CONDITIONAL", "NO-GO"))


class TestBlockers(unittest.TestCase):
    def test_open_blocker_blocks(self):
        manifest = json.loads(json.dumps(CLEAN))
        manifest["blockers"] = [{"key": "X-1", "summary": "Broken checkout",
                                 "status": "open", "owner": "kim", "eta": "2026-01-09"}]
        findings, summary = run(manifest)
        self.assertIn("blockers.open", rules_of(findings))
        self.assertEqual(summary["verdict"], "NO-GO")

    def test_closed_blocker_is_ignored(self):
        manifest = json.loads(json.dumps(CLEAN))
        manifest["blockers"] = [{"key": "X-1", "summary": "Fixed", "status": "closed"}]
        findings, _ = run(manifest)
        self.assertNotIn("blockers.open", rules_of(findings))

    def test_blocker_without_owner_blocks(self):
        manifest = json.loads(json.dumps(CLEAN))
        manifest["blockers"] = [{"key": "X-2", "summary": "No owner", "status": "open"}]
        findings, _ = run(manifest)
        self.assertIn("blockers.unowned", rules_of(findings))


class TestOperations(unittest.TestCase):
    def test_missing_rollback_blocks(self):
        manifest = json.loads(json.dumps(CLEAN))
        manifest["operations"]["rollback_documented"] = False
        findings, _ = run(manifest)
        self.assertIn("ops.rollback.doc", rules_of(findings))

    def test_untested_rollback_is_warning_by_default(self):
        manifest = json.loads(json.dumps(CLEAN))
        manifest["operations"]["rollback_tested"] = False
        findings, summary = run(manifest)
        self.assertIn("ops.rollback.test", rules_of(findings))
        self.assertEqual(summary["verdict"], "CONDITIONAL")
        self.assertEqual(summary["counts"]["block"], 0)

    def test_untested_rollback_blocks_in_strict_mode(self):
        manifest = json.loads(json.dumps(CLEAN))
        manifest["operations"]["rollback_tested"] = False
        findings, summary = run(manifest, strict=True)
        self.assertEqual(summary["counts"]["block"], 1)
        self.assertEqual(summary["verdict"], "NO-GO")


class TestQualityAndSecurity(unittest.TestCase):
    def test_failing_critical_tests_block(self):
        manifest = json.loads(json.dumps(CLEAN))
        manifest["quality"]["critical_tests_passing"] = False
        findings, _ = run(manifest)
        self.assertIn("quality.critical_tests", rules_of(findings))

    def test_low_pass_rate_blocks(self):
        manifest = json.loads(json.dumps(CLEAN))
        manifest["quality"]["test_pass_rate"] = 0.82
        findings, _ = run(manifest)
        self.assertIn("quality.pass_rate.block", rules_of(findings))

    def test_security_review_missing_blocks(self):
        manifest = json.loads(json.dumps(CLEAN))
        manifest["security"]["review_done"] = False
        findings, _ = run(manifest)
        self.assertIn("security.review", rules_of(findings))


class TestData(unittest.TestCase):
    def test_migrations_need_backup_and_dry_run(self):
        manifest = json.loads(json.dumps(CLEAN))
        manifest["data"] = {"migrations": 2, "backup_verified": False, "migration_dry_run": False}
        findings, _ = run(manifest)
        rules = rules_of(findings)
        self.assertIn("data.backup", rules)
        self.assertIn("data.dry_run", rules)

    def test_no_migrations_needs_nothing(self):
        findings, _ = run(CLEAN)
        self.assertNotIn("data.backup", rules_of(findings))


class TestRisks(unittest.TestCase):
    def test_high_unmitigated_risk_blocks(self):
        manifest = json.loads(json.dumps(CLEAN))
        manifest["risks"] = [{"id": "R-1", "summary": "Data loss", "likelihood": 5,
                              "impact": 5, "owner": "kim", "mitigation": "", "status": "open"}]
        findings, summary = run(manifest)
        self.assertIn("risks.high", rules_of(findings))
        self.assertEqual(summary["verdict"], "NO-GO")

    def test_mitigated_high_risk_passes(self):
        manifest = json.loads(json.dumps(CLEAN))
        manifest["risks"] = [{"id": "R-1", "summary": "Data loss", "likelihood": 5,
                              "impact": 5, "owner": "kim", "mitigation": "Rehearsed restore",
                              "status": "mitigated"}]
        findings, _ = run(manifest)
        self.assertNotIn("risks.high", rules_of(findings))


class TestRendering(unittest.TestCase):
    def test_markdown_contains_verdict_and_sections(self):
        findings, summary = rc.evaluate(CLEAN), None
        summary = rc.summarize(CLEAN, findings)
        text = rc.render_markdown(summary)
        self.assertIn("Release readiness scorecard", text)
        self.assertIn("Verdict: GO", text)
        self.assertIn("## Gate status", text)

    def test_markdown_escape_helper(self):
        self.assertEqual(rc._md_escape("a | b\nc"), "a \\| b c")

    def test_single_warning_makes_release_conditional(self):
        manifest = json.loads(json.dumps(CLEAN))
        manifest["comms"]["support_briefed"] = False
        findings, summary = run(manifest)
        self.assertEqual(summary["verdict"], "CONDITIONAL")
        self.assertEqual(summary["counts"]["block"], 0)

    def test_html_is_well_formed_enough(self):
        findings = rc.evaluate(CLEAN)
        text = rc.render_html(rc.summarize(CLEAN, findings))
        self.assertIn("<!doctype html>", text)
        self.assertIn(">GO<", text)
        self.assertEqual(text.count("<main>"), text.count("</main>"))

    def test_html_escapes_script(self):
        manifest = json.loads(json.dumps(CLEAN))
        manifest["meta"]["name"] = "<script>alert(1)</script>"
        findings = rc.evaluate(manifest)
        text = rc.render_html(rc.summarize(manifest, findings))
        self.assertNotIn("<script>alert(1)</script>", text)
        self.assertIn("&lt;script&gt;", text)

    def test_json_output_is_parseable(self):
        findings = rc.evaluate(CLEAN)
        summary = rc.summarize(CLEAN, findings)
        payload = json.loads(json.dumps(summary))
        self.assertEqual(payload["score"], 100)
        self.assertEqual(payload["verdict"], "GO")


class TestCli(unittest.TestCase):
    def _run_cli(self, manifest_path, *extra):
        return subprocess.run(
            [sys.executable, os.path.join(CLI_DIR, "release_confidence.py"), manifest_path] + list(extra),
            capture_output=True, text=True,
        )

    def test_exit_zero_for_clean_release(self):
        result = self._run_cli(os.path.join(CLI_DIR, "examples", "release-manifest.json"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Verdict:", result.stdout)

    def test_exit_two_for_blocking_release(self):
        result = self._run_cli(os.path.join(CLI_DIR, "examples", "release-manifest-risky.json"))
        self.assertEqual(result.returncode, 2, result.stdout)

    def test_fail_on_none_always_zero(self):
        result = self._run_cli(os.path.join(CLI_DIR, "examples", "release-manifest-risky.json"),
                               "--fail-on", "none")
        self.assertEqual(result.returncode, 0)

    def test_json_format(self):
        result = self._run_cli(os.path.join(CLI_DIR, "examples", "release-manifest-risky.json"),
                               "--format", "json", "--fail-on", "none")
        payload = json.loads(result.stdout)
        self.assertEqual(payload["verdict"], "NO-GO")
        self.assertGreater(payload["counts"]["block"], 0)

    def test_out_file_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "scorecard.md")
            result = self._run_cli(os.path.join(CLI_DIR, "examples", "release-manifest.json"),
                                   "--out", out)
            self.assertEqual(result.returncode, 0, result.stderr)
            with open(out, encoding="utf-8") as fh:
                self.assertIn("Release readiness scorecard", fh.read())

    def test_missing_manifest_is_usage_error(self):
        result = self._run_cli("/nonexistent/manifest.json")
        self.assertEqual(result.returncode, 1)
        self.assertIn("manifest not found", result.stderr)

    def test_bad_json_is_usage_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "broken.json")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("{not json")
            result = self._run_cli(path)
            self.assertEqual(result.returncode, 1)
            self.assertIn("invalid JSON", result.stderr)


if __name__ == "__main__":
    unittest.main()
