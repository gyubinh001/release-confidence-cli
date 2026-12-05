# Tests

Unit tests for `release_confidence.py`, using only the standard library.

```bash
python3 -m unittest discover -s tests -v
```

They cover every gate, the scoring and verdict thresholds, `--strict`, `--fail-on`, all three output formats (including HTML escaping) and the exit codes.

Add a test with any rule change: a rule nobody asserts on is a rule that quietly stops working.
