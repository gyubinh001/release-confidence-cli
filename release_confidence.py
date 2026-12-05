#!/usr/bin/env python3
"""
release_confidence.py — turn a release manifest into a go/no-go scorecard.

Zero dependencies. Python 3.8+.

Usage
-----
    python release_confidence.py MANIFEST [--format markdown|html|json]
                                          [--out PATH] [--strict]
                                          [--fail-on block|warn|none]

Exit codes
----------
    0  no blocking findings (or the configured --fail-on level was not reached)
    2  the configured failure level was reached
    1  usage or manifest error

Manifest format: see examples/release-manifest.json and 04-TEMPLATES/release-manifest.json
"""

from __future__ import annotations

import argparse
import datetime as _dt
import html as _html
import json
import os
import sys
from typing import Any, Dict, Iterable, List, Optional, Tuple

__version__ = "1.0.0"

SEVERITY_WEIGHT = {"block": 18, "warn": 6, "info": 2}
SEVERITY_ORDER = {"block": 0, "warn": 1, "info": 2}

GATE_ORDER = {
    "scope": 0, "quality": 1, "security": 2, "operations": 3, "comms": 4,
    "people": 5, "data": 6, "blockers": 7, "risks": 8, "features": 9,
}

GATE_LABELS = {
    "scope": "Scope & freeze",
    "quality": "Quality",
    "security": "Security",
    "operations": "Operations & rollback",
    "comms": "Comms & support",
    "people": "People & ownership",
    "data": "Data & migrations",
    "risks": "Risk register",
    "blockers": "Open blockers",
    "features": "Feature flags",
}

VERDICT_TEXT = {
    "GO": "GO — ship as planned",
    "CONDITIONAL": "CONDITIONAL — ship only after the listed warnings are cleared or accepted by the release approver",
    "NO-GO": "NO-GO — at least one blocking finding must be closed first",
}


class ManifestError(Exception):
    """Raised when the manifest cannot be read or is structurally unusable."""


class Finding:
    __slots__ = ("rule", "gate", "severity", "title", "detail", "fix")

    def __init__(self, rule: str, gate: str, severity: str, title: str, detail: str, fix: str):
        self.rule = rule
        self.gate = gate
        self.severity = severity
        self.title = title
        self.detail = detail
        self.fix = fix

    def as_dict(self) -> Dict[str, str]:
        return {
            "rule": self.rule,
            "gate": self.gate,
            "severity": self.severity,
            "title": self.title,
            "detail": self.detail,
            "fix": self.fix,
        }


# --------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------

def load_manifest(path: str) -> Dict[str, Any]:
    """Read a JSON manifest (or YAML when PyYAML happens to be installed)."""
    if not os.path.exists(path):
        raise ManifestError("manifest not found: %s" % path)
    with open(path, "r", encoding="utf-8") as fh:
        raw = fh.read()
    ext = os.path.splitext(path)[1].lower()
    if ext in (".yaml", ".yml"):
        try:
            import yaml  # type: ignore
        except ImportError:
            raise ManifestError(
                "YAML manifest given but PyYAML is not installed. "
                "Use a .json manifest, or run: pip install pyyaml"
            )
        data = yaml.safe_load(raw)
    else:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ManifestError("invalid JSON in %s: %s" % (path, exc))
    if not isinstance(data, dict):
        raise ManifestError("manifest root must be an object")
    return data


def _section(manifest: Dict[str, Any], name: str) -> Dict[str, Any]:
    value = manifest.get(name)
    return value if isinstance(value, dict) else {}


def _num(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _truthy(value: Any) -> Optional[bool]:
    """True/False for real booleans, None when the manifest is silent."""
    if isinstance(value, bool):
        return value
    if value is None:
        return None
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("true", "yes", "y", "1"):
            return True
        if lowered in ("false", "no", "n", "0"):
            return False
    return None


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip()) or value == []


# --------------------------------------------------------------------------
# Rules
# --------------------------------------------------------------------------

def evaluate(manifest: Dict[str, Any], strict: bool = False) -> List[Finding]:
    findings: List[Finding] = []

    def add(rule: str, gate: str, severity: str, title: str, detail: str, fix: str) -> None:
        findings.append(Finding(rule, gate, severity, title, detail, fix))

    # ---- scope & freeze -------------------------------------------------
    scope = _section(manifest, "scope")
    frozen = _truthy(scope.get("frozen"))
    if frozen is False:
        add("scope.freeze", "scope", "warn",
            "Scope is not frozen",
            "The release scope can still change, so every readiness check made today can go stale.",
            "Set a freeze date, announce it, and route exceptions through the release approver.")
    exceptions = int(_num(scope.get("exceptions"), 0))
    if exceptions >= 3:
        add("scope.exceptions", "scope", "warn",
            "%d scope exceptions approved" % exceptions,
            "A high exception count usually means the release is carrying work nobody planned for.",
            "Review each exception with the release approver; defer anything that is not required for the release goal.")
    elif exceptions > 0:
        add("scope.exceptions.small", "scope", "info",
            "%d scope exception(s)" % exceptions,
            "Exceptions are allowed but each one needs a test and a rollback story.",
            "Confirm every exception has passing tests and is documented in the release notes.")

    # ---- quality --------------------------------------------------------
    quality = _section(manifest, "quality")
    critical = _truthy(quality.get("critical_tests_passing"))
    if critical is False:
        add("quality.critical_tests", "quality", "block",
            "Critical tests are failing",
            "A release cannot be signed off while its critical-path tests fail.",
            "Fix or quarantine the failing critical tests, or move the affected work out of this release.")
    rate = quality.get("test_pass_rate")
    if rate is not None:
        rate_value = _num(rate, 1.0)
        if rate_value < 0.90:
            add("quality.pass_rate.block", "quality", "block",
                "Test pass rate is %.1f%%" % (rate_value * 100),
                "Below 90% the failure set is too large to triage before release.",
                "Triage the failures: fix, quarantine with an owner, or reduce scope.")
        elif rate_value < 0.95:
            add("quality.pass_rate.warn", "quality", "warn",
                "Test pass rate is %.1f%%" % (rate_value * 100),
                "Below the 95% threshold this kit recommends for a planned release.",
                "List the known failures, owner each one, and record them as accepted risk.")
    defects = int(_num(quality.get("known_defects"), 0))
    if defects > 10:
        add("quality.known_defects", "quality", "warn",
            "%d known defects in the release build" % defects,
            "A large known-defect count pushes support load after release.",
            "Split defects into must-fix and accept-with-note; give support the accepted list.")
    elif defects > 0:
        add("quality.known_defects.info", "quality", "info",
            "%d known defect(s) accepted" % defects,
            "Accepted defects still reach customers.",
            "Make sure each one is in the release notes and in the support brief.")

    # ---- security -------------------------------------------------------
    security = _section(manifest, "security")
    for key, rule, title, detail, fix in (
        ("review_done", "security.review",
         "Security review not completed",
         "Changes touching auth, permissions, payments, or personal data need a recorded review before release.",
         "Book the review or record the approver's written sign-off in the release ticket."),
        ("dependency_scan_clean", "security.dependencies",
         "Dependency scan has unresolved high findings",
         "A shipped dependency with a known high-severity vulnerability is a post-release incident waiting to happen.",
         "Patch, upgrade, or record a documented exception with an expiry date."),
        ("secrets_scan_clean", "security.secrets",
         "Secrets scan is not clean",
         "Credentials in the build or repository must be removed and rotated, not just deleted.",
         "Remove the secret, rotate it, and confirm the scan passes before release."),
    ):
        if _truthy(security.get(key)) is False:
            add(rule, "security", "block", title, detail, fix)

    # ---- operations -----------------------------------------------------
    ops = _section(manifest, "operations")
    if _truthy(ops.get("rollback_documented")) is False:
        add("ops.rollback.doc", "operations", "block",
            "No documented rollback plan",
            "If the release goes wrong at 2 a.m., nobody should be designing the rollback then.",
            "Write the rollback steps, including data implications and who can approve the decision.")
    if _truthy(ops.get("rollback_tested")) is False:
        add("ops.rollback.test", "operations", "block" if strict else "warn",
            "Rollback plan has never been tested",
            "An untested rollback is a plan, not a capability.",
            "Run the rollback once in staging and record how long it took as the realistic worst case.")
    for key, rule, title, detail, fix in (
        ("monitoring_dashboards", "ops.monitoring",
         "Monitoring dashboard not confirmed",
         "You need the one screen that shows whether this release is healthy before you press the button.",
         "Link the dashboard in the release ticket and name who watches it for the first hour."),
        ("alerts_configured", "ops.alerts",
         "Alerts not confirmed for the changed surface",
         "Silent failure looks exactly like a quiet success until customers report it.",
         "Confirm error-rate and latency alerts cover the changed endpoints."),
    ):
        if _truthy(ops.get(key)) is False:
            add(rule, "operations", "warn", title, detail, fix)
    if _blank(ops.get("runbook_link")):
        add("ops.runbook", "operations", "warn",
            "No runbook link on the release",
            "The person on call at release time may not be the person who built it.",
            "Add a link to the runbook or rollback doc in the release ticket.")

    # ---- comms ----------------------------------------------------------
    comms = _section(manifest, "comms")
    for key, rule, title, detail, fix in (
        ("release_notes_ready", "comms.notes",
         "Release notes are not ready",
         "Notes written after the release are written under pressure and usually miss the customer-visible change.",
         "Draft the customer-facing notes now; they double as the description for the internal announcement."),
        ("support_briefed", "comms.support",
         "Support has not been briefed",
         "The first reports arrive at support, not engineering.",
         "Send support the change list, the top three things that can break, and the escalation path."),
        ("stakeholders_notified", "comms.stakeholders",
         "Stakeholders have not been notified",
         "Sales, success, and leadership plan around releases whether or not they are told.",
         "Send the release window, customer impact, and rollback plan to the stakeholder list."),
    ):
        if _truthy(comms.get(key)) is False:
            add(rule, "comms", "warn", title, detail, fix)

    # ---- people ---------------------------------------------------------
    people = _section(manifest, "people")
    if _truthy(people.get("release_captain_assigned")) is False:
        add("people.captain", "people", "block",
            "No release captain",
            "Someone must own the go/no-go decision and the first hour after deploy.",
            "Name one person for this release and record them in the release ticket.")
    if _truthy(people.get("oncall_confirmed")) is False:
        add("people.oncall", "people", "warn",
            "On-call for the release window is not confirmed",
            "A release with no confirmed responder extends every incident.",
            "Confirm the on-call engineer and their working hours for the release window.")
    if _blank(people.get("change_approver")):
        add("people.approver", "people", "warn",
            "No change approver recorded",
            "A go decision with no named approver is an opinion, not an approval.",
            "Record who can say go and who can say stop.")

    # ---- data -----------------------------------------------------------
    data = _section(manifest, "data")
    migrations = int(_num(data.get("migrations"), 0))
    if migrations > 0:
        if _truthy(data.get("backup_verified")) is False:
            add("data.backup", "data", "block",
                "%d migration(s) with no verified backup" % migrations,
                "A migration without a restorable backup turns a bad deploy into data loss.",
                "Take a backup, restore it somewhere else, and record the restore time.")
        if _truthy(data.get("migration_dry_run")) is False:
            add("data.dry_run", "data", "block",
                "%d migration(s) not dry-run" % migrations,
                "Migrations fail on data shapes that tests do not contain.",
                "Run the migration against a recent production snapshot and record the duration.")
        if migrations > 10:
            add("data.volume", "data", "warn",
                "%d migrations in one release" % migrations,
                "Large migration batches are hard to roll back and hard to review.",
                "Split the batch if the schema allows it, or schedule a longer release window.")

    # ---- blockers -------------------------------------------------------
    blockers = manifest.get("blockers") or []
    if isinstance(blockers, list):
        open_blockers = []
        for item in blockers:
            if not isinstance(item, dict):
                continue
            status = str(item.get("status", "open")).strip().lower()
            if status in ("closed", "done", "resolved", "cancelled", "canceled"):
                continue
            open_blockers.append(item)

        for item in open_blockers:
            key = str(item.get("key") or item.get("id") or "unkeyed")
            summary = str(item.get("summary") or "untitled blocker")
            eta = item.get("eta")
            if _blank(item.get("owner")) or _blank(eta):
                add("blockers.unowned", "blockers", "block",
                    "%s is open with no owner or no ETA" % key,
                    "%s — an open blocker without an owner and an ETA has no path to closed." % summary,
                    "Assign an owner and a date, or move the release.")
            else:
                add("blockers.open", "blockers", "block",
                    "%s is still open" % key,
                    "%s — owner %s, ETA %s." % (summary, item.get("owner"), eta),
                    "Close it, or record the approver's decision to ship with it.")

    # ---- risks ----------------------------------------------------------
    risks = manifest.get("risks") or []
    if isinstance(risks, list):
        for risk in risks:
            if not isinstance(risk, dict):
                continue
            rid = str(risk.get("id") or "risk")
            summary = str(risk.get("summary") or "untitled risk")
            likelihood = _num(risk.get("likelihood"), 0)
            impact = _num(risk.get("impact"), 0)
            score = likelihood * impact
            status = str(risk.get("status", "open")).strip().lower()
            mitigated = status in ("mitigated", "accepted", "closed")
            if score >= 15 and not mitigated:
                add("risks.high", "risks", "block",
                    "%s scores %d (likelihood %.0f x impact %.0f)" % (rid, int(score), likelihood, impact),
                    "%s — high-score risks must be mitigated or formally accepted before release." % summary,
                    "Mitigate it, or record the approver's accepted-risk decision with a review date.")
            elif score >= 8 and not mitigated and _blank(risk.get("mitigation")):
                add("risks.unmitigated", "risks", "warn",
                    "%s has no mitigation" % rid,
                    "%s — score %d with no planned mitigation." % (summary, int(score)),
                    "Write the mitigation or the detection step that tells you it is happening.")
            if not mitigated and _blank(risk.get("owner")):
                add("risks.unowned", "risks", "warn",
                    "%s has no owner" % rid,
                    "%s — a risk with no owner is watched by nobody." % summary,
                    "Name an owner who reports on it at the go/no-go meeting.")

    # ---- features -------------------------------------------------------
    features = manifest.get("features") or []
    if isinstance(features, list):
        for feature in features:
            if not isinstance(feature, dict):
                continue
            name = str(feature.get("name") or "unnamed feature")
            if _truthy(feature.get("flag_default_off")) is False:
                add("features.default_on", "features", "warn",
                    "%s ships enabled by default" % name,
                    "A new feature on by default cannot be turned off without another deploy.",
                    "Ship behind an off-by-default flag; enable it after the first healthy hour.")
            if _truthy(feature.get("documented")) is False:
                add("features.undocumented", "features", "info",
                    "%s is not documented" % name,
                    "Undocumented behaviour becomes a support ticket.",
                    "Add it to the release notes and the support brief.")

    return findings


# --------------------------------------------------------------------------
# Scoring
# --------------------------------------------------------------------------

def score(findings: Iterable[Finding]) -> int:
    total = 100
    for finding in findings:
        total -= SEVERITY_WEIGHT.get(finding.severity, 0)
    return max(0, total)


def verdict(findings: List[Finding], total_score: int) -> str:
    """A block, or a score under 70, is NO-GO. Any warning makes the release
    conditional: it ships only once each warning is closed or formally accepted."""
    if any(f.severity == "block" for f in findings) or total_score < 70:
        return "NO-GO"
    if any(f.severity == "warn" for f in findings) or total_score < 85:
        return "CONDITIONAL"
    return "GO"


def summarize(manifest: Dict[str, Any], findings: List[Finding], strict: bool = False) -> Dict[str, Any]:
    meta = _section(manifest, "meta")
    total = score(findings)
    decided = verdict(findings, total)
    counts = {"block": 0, "warn": 0, "info": 0}
    for finding in findings:
        counts[finding.severity] = counts.get(finding.severity, 0) + 1
    return {
        "tool_version": __version__,
        "generated_at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "strict": strict,
        "release": {
            "name": meta.get("name") or "Unnamed release",
            "version": meta.get("version") or "",
            "planned_release": meta.get("planned_release") or "",
            "owner": meta.get("owner") or "",
        },
        "score": total,
        "verdict": decided,
        "verdict_text": VERDICT_TEXT[decided],
        "counts": counts,
        "findings": [f.as_dict() for f in sorted(
            findings, key=lambda f: (SEVERITY_ORDER.get(f.severity, 9), GATE_ORDER.get(f.gate, 99), f.rule))],
    }


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------

def _md_escape(text: Any) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def render_markdown(summary: Dict[str, Any]) -> str:
    rel = summary["release"]
    title_bits = [rel["name"]]
    if rel["version"]:
        title_bits.append(rel["version"])
    lines: List[str] = []
    lines.append("# Release readiness scorecard — %s" % " ".join(title_bits))
    lines.append("")
    lines.append("**Verdict: %s** · Score: **%d/100** · %d blocking, %d warning, %d note(s)"
                 % (summary["verdict"], summary["score"],
                    summary["counts"]["block"], summary["counts"]["warn"], summary["counts"]["info"]))
    lines.append("")
    detail_bits = []
    if rel["planned_release"]:
        detail_bits.append("Planned release: %s" % rel["planned_release"])
    if rel["owner"]:
        detail_bits.append("Release captain: %s" % rel["owner"])
    if detail_bits:
        lines.append(" · ".join(detail_bits) + "  ")
    lines.append("Generated %s by release_confidence %s%s"
                 % (summary["generated_at"], summary["tool_version"],
                    " (strict mode)" if summary["strict"] else ""))
    lines.append("")
    lines.append("> %s" % summary["verdict_text"])
    lines.append("")

    # Gate table
    gates: Dict[str, List[Dict[str, str]]] = {}
    for finding in summary["findings"]:
        gates.setdefault(finding["gate"], []).append(finding)

    lines.append("## Gate status")
    lines.append("")
    lines.append("| Gate | Status | Findings |")
    lines.append("| --- | --- | --- |")
    gate_order = ["scope", "quality", "security", "operations", "comms",
                  "people", "data", "blockers", "risks", "features"]
    seen = set()
    for gate in gate_order + [g for g in gates if g not in gate_order]:
        if gate in seen:
            continue
        seen.add(gate)
        items = gates.get(gate, [])
        if not items:
            status = "PASS"
            text = "No findings"
        else:
            worst = min(items, key=lambda i: SEVERITY_ORDER.get(i["severity"], 9))["severity"]
            status = {"block": "BLOCKED", "warn": "WARN", "info": "NOTE"}[worst]
            text = "; ".join(_md_escape(i["title"]) for i in items)
        lines.append("| %s | %s | %s |" % (GATE_LABELS.get(gate, gate.title()), status, text))
    lines.append("")

    blocks = [f for f in summary["findings"] if f["severity"] == "block"]
    warns = [f for f in summary["findings"] if f["severity"] == "warn"]

    lines.append("## Must close before release")
    lines.append("")
    if blocks:
        for index, finding in enumerate(blocks, start=1):
            lines.append("%d. **%s** — %s  " % (index, finding["title"], finding["detail"]))
            lines.append("   _Action:_ %s" % finding["fix"])
    else:
        lines.append("Nothing blocking. Keep the evidence attached to the release ticket.")
    lines.append("")

    lines.append("## Fix or accept")
    lines.append("")
    if warns:
        for index, finding in enumerate(warns, start=1):
            lines.append("%d. **%s** — %s  " % (index, finding["title"], finding["fix"]))
    else:
        lines.append("No warnings.")
    lines.append("")

    notes = [f for f in summary["findings"] if f["severity"] == "info"]
    if notes:
        lines.append("## Notes for the release notes or support brief")
        lines.append("")
        for finding in notes:
            lines.append("- %s — %s" % (finding["title"], finding["fix"]))
        lines.append("")

    lines.append("---")
    lines.append("")
    lines.append("Scoring: start at 100, subtract 18 per blocking finding, 6 per warning, 2 per note. "
                 "A blocking finding, or a score below 70, is NO-GO. Any warning makes the release "
                 "CONDITIONAL: it ships once each warning is closed or formally accepted.")
    lines.append("")
    return "\n".join(lines)


def render_html(summary: Dict[str, Any]) -> str:
    rel = summary["release"]
    verdict_class = {"GO": "go", "CONDITIONAL": "cond", "NO-GO": "nogo"}[summary["verdict"]]
    title = " ".join(x for x in [rel["name"], rel["version"]] if x)

    def rows_for(gate: str) -> str:
        items = [f for f in summary["findings"] if f["gate"] == gate]
        if not items:
            return ""
        out = []
        for item in items:
            out.append(
                "<tr class='%s'><td>%s</td><td>%s</td><td>%s</td></tr>"
                % (item["severity"], _html.escape(item["title"]),
                   _html.escape(item["detail"]), _html.escape(item["fix"]))
            )
        return "".join(out)

    gate_blocks = []
    gate_order = ["scope", "quality", "security", "operations", "comms",
                  "people", "data", "blockers", "risks", "features"]
    for gate in gate_order:
        rows = rows_for(gate)
        if not rows:
            continue
        gate_blocks.append(
            "<section><h2>%s</h2><table><thead><tr><th>Finding</th><th>Why it matters</th><th>Action</th></tr></thead>"
            "<tbody>%s</tbody></table></section>" % (_html.escape(GATE_LABELS.get(gate, gate.title())), rows)
        )

    return """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Release readiness — %(title)s</title>
<style>
:root{--ink:#101828;--muted:#5b6472;--line:#e4e7ec;--block:#b42318;--warn:#b54708;--info:#175cd3;--go:#067647;--cond:#b54708;--nogo:#b42318;}
*{box-sizing:border-box}
body{margin:0;padding:40px 24px 64px;font:16px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,Roboto,Arial,sans-serif;color:var(--ink);background:#f7f8fa}
main{max-width:900px;margin:0 auto;background:#fff;border:1px solid var(--line);border-radius:14px;padding:40px}
h1{font-size:30px;margin:0 0 6px;letter-spacing:-.02em}
h2{font-size:18px;margin:34px 0 10px}
.meta{color:var(--muted);font-size:14px;margin-bottom:22px}
.verdict{display:flex;gap:18px;align-items:center;border:1px solid var(--line);border-radius:12px;padding:18px 20px;margin:0 0 8px}
.badge{font-weight:700;font-size:14px;letter-spacing:.06em;padding:8px 12px;border-radius:999px;color:#fff;white-space:nowrap}
.badge.go{background:var(--go)}.badge.cond{background:var(--cond)}.badge.nogo{background:var(--nogo)}
.score{font-size:15px;color:var(--muted)}
.score b{color:var(--ink);font-size:22px}
table{width:100%%;border-collapse:collapse;font-size:14px}
th,td{text-align:left;padding:10px 12px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted)}
tr.block td:first-child{border-left:3px solid var(--block);font-weight:600}
tr.warn td:first-child{border-left:3px solid var(--warn);font-weight:600}
tr.info td:first-child{border-left:3px solid var(--info)}
footer{margin-top:34px;color:var(--muted);font-size:13px;border-top:1px solid var(--line);padding-top:16px}
</style></head>
<body><main>
<h1>Release readiness — %(title)s</h1>
<div class="meta">%(meta)s</div>
<div class="verdict"><span class="badge %(vclass)s">%(verdict)s</span>
<span class="score">Score <b>%(score)d</b>/100 · %(blocks)d blocking · %(warns)d warning · %(notes)d note</span></div>
<p>%(verdict_text)s</p>
%(gates)s
<footer>Generated %(generated)s by release_confidence %(version)s%(strict)s.<br>
Scoring: 100 minus 18 per blocking finding, 6 per warning, 2 per note. A blocking finding, or a score below 70, is NO-GO; any warning makes the release conditional.</footer>
</main></body></html>
""" % {
        "title": _html.escape(title or "Unnamed release"),
        "meta": _html.escape(" · ".join(x for x in [
            ("Planned release: %s" % rel["planned_release"]) if rel["planned_release"] else "",
            ("Release captain: %s" % rel["owner"]) if rel["owner"] else "",
        ] if x)),
        "vclass": verdict_class,
        "verdict": summary["verdict"],
        "score": summary["score"],
        "blocks": summary["counts"]["block"],
        "warns": summary["counts"]["warn"],
        "notes": summary["counts"]["info"],
        "verdict_text": _html.escape(summary["verdict_text"]),
        "gates": "\n".join(gate_blocks) or "<p>No findings.</p>",
        "generated": _html.escape(summary["generated_at"]),
        "version": summary["tool_version"],
        "strict": " (strict mode)" if summary["strict"] else "",
    }


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="release_confidence",
        description="Turn a release manifest into a go/no-go scorecard.",
    )
    parser.add_argument("manifest", help="path to a .json (or .yaml with PyYAML) release manifest")
    parser.add_argument("--format", choices=("markdown", "html", "json"), default="markdown",
                        help="output format (default: markdown)")
    parser.add_argument("--out", help="write the scorecard to this path instead of stdout")
    parser.add_argument("--strict", action="store_true",
                        help="treat an untested rollback plan as blocking")
    parser.add_argument("--fail-on", choices=("block", "warn", "none"), default="block",
                        help="exit 2 when this severity or worse is found (default: block)")
    parser.add_argument("--version", action="version", version="release_confidence %s" % __version__)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        manifest = load_manifest(args.manifest)
    except ManifestError as exc:
        print("release_confidence: %s" % exc, file=sys.stderr)
        return 1

    findings = evaluate(manifest, strict=args.strict)
    summary = summarize(manifest, findings, strict=args.strict)

    if args.format == "markdown":
        output = render_markdown(summary)
    elif args.format == "html":
        output = render_html(summary)
    else:
        output = json.dumps(summary, indent=2, ensure_ascii=False)

    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(output)
            if not output.endswith("\n"):
                fh.write("\n")
        print("release_confidence: wrote %s (%s, verdict %s, score %d)"
              % (args.out, args.format, summary["verdict"], summary["score"]), file=sys.stderr)
    else:
        print(output)

    if args.fail_on == "none":
        return 0
    if args.fail_on == "block" and summary["counts"]["block"] > 0:
        return 2
    if args.fail_on == "warn" and (summary["counts"]["block"] or summary["counts"]["warn"]):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
