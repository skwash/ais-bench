# synthetic-v1

Synthetic AIS messages with golden decoded values. License: CC0-1.0. The files are committed so that every run uses the same bytes.

Regenerate the set (about 40 seconds). The result must have the sha256 in `synthetic-v1.json`:

```
uv run ais-bench generate --profile profiles/realistic-v1.toml --seed 1 --messages 200000 --id synthetic-v1 --out <dir>
```

Check the committed files with `uv run ais-bench verify --dataset datasets/synthetic-v1/synthetic-v1`.
