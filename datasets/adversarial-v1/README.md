# adversarial-v1

Valid messages broken in one known way, with the expected outcome of each case. License: CC0-1.0. The files are committed so that every run uses the same bytes.

Regenerate the set. The result must have the sha256 values in `adversarial-v1.json`:

```
uv run ais-bench generate-adversarial --profile profiles/realistic-v1.toml --seed 1 --per-mutation 100 --id adversarial-v1 --out <dir>
```

Check the committed files with `uv run ais-bench verify --dataset datasets/adversarial-v1/adversarial-v1`.
