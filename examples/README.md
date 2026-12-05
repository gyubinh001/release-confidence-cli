# Examples

| File | What it is |
| --- | --- |
| `release-manifest.json` | A healthy Payments API release — scores **GO (96/100)** with two notes |
| `release-manifest-risky.json` | The same shape with almost everything wrong — **NO-GO**, 11 blocking findings, exit code 2 |
| `sample-scorecard.md` | The rendered Markdown scorecard produced from the healthy manifest |
| `github-action.yml` | A GitHub Actions workflow that runs the scorecard on every manifest change, comments the verdict on the pull request and keeps the scorecard as an artifact |

Try them from the repository root:

```bash
python3 release_confidence.py examples/release-manifest.json
python3 release_confidence.py examples/release-manifest-risky.json --format html --out scorecard.html
```

Copy one of the manifests as the starting point for your own `release/release.json`.
