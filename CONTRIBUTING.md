# Contributing

Open an issue before a large change.

```bash
pip install -r requirements.txt
python -m pytest -q          # 31 tests
python -m mirror validate    # 17 known-answer checks
```

Rules: a model change updates `MODEL.md` and keeps `mirror validate` at 17/17; observed, assumed and simulated values stay separated and labelled; every result shown must be reproducible from a stored experiment.
