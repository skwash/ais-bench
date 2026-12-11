# vernon-2016

Raw NMEA from one AIS receiver in Vernon, France. Five days, 2016-03-29 to 2016-04-02.

| Item        | Value                                                                                   |
|-------------|-----------------------------------------------------------------------------------------|
| Source      | https://github.com/caribewave/vessels-monitoring, `data/log_ais`, pinned in `recipe.json` |
| License     | MIT (CaribeWave, 2016)                                                                  |
| Visibility  | `public`                                                                                |
| Size        | 395,200 lines, 24.5 MB uncompressed                                                     |
| Golden file | None. The data is real, so only synthetic datasets have exact ground truth.             |

## Build

```
uv run python datasets/vernon-2016/convert.py --out data
uv run ais-bench verify --dataset data/vernon-2016 --expected-sha256 $(python3 -c "import json;print(json.load(open('datasets/vernon-2016/recipe.json'))['sha256'])")
```

The script downloads each file at the pinned commit, checks its SHA-256 against `recipe.json`, converts it, and checks the dataset SHA-256.

## Conversion

- A source line is `YYYY-MM-DD HH:MM:SS, !AIVDM...` with CR LF line ends.
- The time is local time in Paris. The script converts it to UTC milliseconds. No clock change falls in these days.
- The raw line is the sentence after the comma and space, without the CR LF.
- The source has a resolution of one second. Order in the file is capture order.

## Content

Types 1, 2, 3, 4, 5, 8, 20, and 23 only. About 1% of messages are multipart. About 16% of messages repeat a message from the last 1,000. Run `ais-bench describe` for the other numbers.

Use this dataset for performance and for agreement between libraries. Use the synthetic dataset for accuracy and for the types that this dataset lacks.
