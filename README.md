# release-confidence

**Turn a release manifest into a go/no-go scorecard — in one command, with zero dependencies.**

You describe the release once in a small JSON file (scope frozen? critical tests green? rollback tested? migrations backed up? open blockers? top risks?). `release_confidence.py` reads it and gives you back a scored, gate-by-gate scorecard: **GO**, **CONDITIONAL**, or **NO-GO**, with the exact findings that must be closed before you ship.

Use it in a terminal before a go/no-go meeting, or in CI so a release with an open blocker cannot be tagged by accident.

```bash
python3 release_confidence.py examples/release-manifest.json
```

```text
# Release readiness scorecard — Payments API 2.14.0

**Verdict: GO** · Score: **96/100** · 0 blocking, 0 warning, 2 note(s)

| Gate | Status | Findings |
| --- | --- | --- |
| Scope & freeze | NOTE | 1 scope exception(s) |
| Quality | NOTE | 2 known defect(s) accepted |
| Security | PASS | No findings |
| Operations & rollback | PASS | No findings |
| Comms & support | PASS | No findings |
| People & ownership | PASS | No findings |
| Data & migrations | PASS | No findings |
| Open blockers | PASS | No findings |
| Risk register | PASS | No findings |
| Feature flags | PASS | No findings |
```

Run the deliberately messy example to see the other side:

```bash
python3 release_confidence.py examples/release-manifest-risky.json   # exit code 2, NO-GO, 11 blocking findings
```

> **Want the full team system?**
> The free CLI above is one piece of the **[Release Confidence Kit](https://gyubinh.gumroad.com/l/release-confidence-kit)** — the paid kit adds the **60-point Jira release checklist**, **12 AI review prompts**, **15 JQL queries**, **8 Jira automation recipes**, **6 templates** (go/no-go agenda, release notes, risk register, rollback runbook, stakeholder update, release manifest) and a **6-page Field Guide PDF**.
> Launch offer: **40% off with code `LAUNCH40`** → <https://gyubinh.gumroad.com/l/release-confidence-kit>

## Why

Release failures are rarely one big mistake. They are a rollback nobody tested, a blocker nobody owned, a migration without a restore, a support team that learns about the change from customers. Every one of those is checkable *before* the release, if somebody asks the question in time.

This tool asks all of them at once, the same way every time, and turns the answers into a number and a verdict you can attach to the release ticket.

## Install

No install, no dependencies. Python 3.8+ and the single file.

```bash
git clone https://github.com/gyubinh001/release-confidence-cli.git
cd release-confidence-cli
python3 release_confidence.py --version
```

Or drop `release_confidence.py` straight into your repository (it is MIT licensed, so you can vendor it into your own tooling).

Optional: YAML manifests work when PyYAML is available (`pip install pyyaml`). JSON needs nothing.

## Usage

```
python3 release_confidence.py MANIFEST [--format markdown|html|json]
                                      [--out PATH]
                                      [--strict]
                                      [--fail-on block|warn|none]
```

| Option | What it does |
| --- | --- |
| `--format markdown` | Scorecard as Markdown (default) — paste into a PR, wiki page or release ticket |
| `--format html` | Standalone HTML page for a release dashboard |
| `--format json` | Machine-readable result for your own scripts |
| `--out PATH` | Write to a file instead of stdout |
| `--strict` | Treat an untested rollback plan as blocking instead of a warning |
| `--fail-on block` | Exit `2` when any blocking finding exists (default) |
| `--fail-on warn` | Exit `2` on the first warning too (gates harder) |
| `--fail-on none` | Always exit `0` — report only |

Exit codes: `0` nothing blocking, `2` the configured failure level was reached, `1` usage or manifest error.

## The manifest

One JSON object. Every section is optional — a missing section simply adds no findings, so you can start with three keys and grow.

```json
{
  "meta": {
    "name": "Payments API",
    "version": "2.14.0",
    "planned_release": "2026-12-17",
    "owner": "Dana Whitfield",
    "team": "Payments"
  },
  "scope":     { "frozen": true, "freeze_date": "2026-12-10", "exceptions": 1 },
  "quality":   { "test_pass_rate": 0.97, "critical_tests_passing": true, "known_defects": 2 },
  "security":  { "review_done": true, "dependency_scan_clean": true, "secrets_scan_clean": true },
  "operations": {
    "rollback_documented": true,
    "rollback_tested": true,
    "monitoring_dashboards": true,
    "alerts_configured": true,
    "runbook_link": "https://wiki.example.com/payments/api-runbook"
  },
  "comms":     { "release_notes_ready": true, "support_briefed": true, "stakeholders_notified": true },
  "people":    { "release_captain_assigned": true, "oncall_confirmed": true, "change_approver": "Priya Raman" },
  "data":      { "migrations": 1, "migration_dry_run": true, "backup_verified": true },
  "blockers":  [ { "key": "PAY-412", "summary": "Retry storm on 429", "status": "closed", "owner": "min.ji", "eta": "2026-12-12" } ],
  "risks":     [ { "id": "R-1", "summary": "Processor latency spike", "likelihood": 3, "impact": 4,
                   "owner": "lee.hana", "mitigation": "Fallback route behind flag", "status": "mitigated" } ],
  "features":  [ { "name": "Partial refunds", "flag": "payments.partial_refunds",
                   "flag_default_off": true, "documented": true } ]
}
```

Full examples: [`examples/release-manifest.json`](examples/release-manifest.json) (healthy) and [`examples/release-manifest-risky.json`](examples/release-manifest-risky.json) (everything wrong at once).

## What it checks

Ten gates, each rule weighted by severity: **block** −18, **warn** −6, **note** −2.

| Gate | Rule | Default severity |
| --- | --- | --- |
| Scope & freeze | scope not frozen | warn |
| Scope & freeze | 3+ approved exceptions / 1–2 exceptions | warn / note |
| Quality | critical tests failing | **block** |
| Quality | test pass rate < 90% / < 95% | **block** / warn |
| Quality | more than 10 known defects / 1–10 defects | warn / note |
| Security | review not completed, dependency scan dirty, secrets scan dirty | **block** |
| Operations & rollback | no documented rollback plan | **block** |
| Operations & rollback | rollback never tested | warn (**block** with `--strict`) |
| Operations & rollback | monitoring or alerts unconfirmed, no runbook link | warn |
| Comms & support | release notes not ready, support not briefed, stakeholders not notified | warn |
| People & ownership | no release captain | **block** |
| People & ownership | on-call unconfirmed, no change approver recorded | warn |
| Data & migrations | migrations without a verified backup or a dry run | **block** |
| Data & migrations | more than 10 migrations in one release | warn |
| Open blockers | blocker still open (owner + ETA recorded / missing either) | **block** |
| Risk register | risk score ≥ 15 and not mitigated/accepted | **block** |
| Risk register | score ≥ 8 with no mitigation, or no owner | warn |
| Feature flags | ships enabled by default | warn |
| Feature flags | not documented | note |

**Verdict:** any blocking finding — or a score below 70 — is **NO-GO**. Any warning — or a score below 85 — is **CONDITIONAL**: it ships once each warning is closed or formally accepted by the release approver. Otherwise **GO**.

## GitHub Actions

Gate every pull request that touches a release manifest, and keep the scorecard as an artifact:

```yaml
name: release-readiness
on:
  pull_request:
    paths: ["release/*.json"]
  workflow_dispatch:

permissions:
  contents: read

jobs:
  scorecard:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - name: Build the scorecard
        run: |
          python release_confidence.py release/release.json \
            --out scorecard.md --format markdown
        # append --fail-on warn to make warnings fail the job as well
      - name: Upload the scorecard
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: release-scorecard
          path: scorecard.md
          retention-days: 90
```

A fuller version that also comments the verdict on the pull request is in [`examples/github-action.yml`](examples/github-action.yml).

## Tests

```bash
python3 -m unittest discover -s tests -v
```

28 tests cover every gate, the scoring, the strict mode, all three output formats (including HTML escaping) and the exit codes.

## FAQ

**Is the manifest committed to the repo?** That is the usual setup: `release/release.json` in the release branch, reviewed like any other change. Secrets never belong in it — the file checks *whether* a scan was clean, it does not hold the credentials.

**Can I use it without Jira?** Yes. `blockers` is just a list; the `key` field can be a GitHub issue number, a Linear ID or anything you track.

**Does it run offline?** Yes. No network, no telemetry, no accounts.

## License

MIT — see [LICENSE](LICENSE). Use it at work, fork it, vendor it into your platform tooling.

---

**Want the full team system?** The **[Release Confidence Kit](https://gyubinh.gumroad.com/l/release-confidence-kit)** adds the **60-point Jira release checklist**, **12 AI review prompts** (pre-mortem, rollback review, release-notes drafting, incident-ready support brief and more), **15 JQL queries**, **8 Jira automation recipes**, **6 ready-to-fill templates** and a **6-page Field Guide PDF** that explains how to run the go/no-go meeting in 20 minutes.
Launch offer: **40% off with code `LAUNCH40`** → <https://gyubinh.gumroad.com/l/release-confidence-kit>
