"""Check the encoder against pyais: encode random messages and compare every shared field.

Run it in an environment that has pyais installed:
    uv run --group crosscheck python scripts/crosscheck.py
A mismatch means an encoder bug, a decoder bug, or an ambiguity in the spec.
"""

import argparse
import collections
import enum
import math

import pyais

from ais_bench.generator.encode import encode, to_canonical
from ais_bench.generator.nmea import sentences
from ais_bench.generator.rng import Rng
from ais_bench.generator.sample import uniform_raw
from ais_bench.generator.schema import MESSAGE_SCHEMAS

GLOBAL_RENAME = {
    "status": "nav_status",
    "speed": "sog",
    "accuracy": "position_accuracy",
    "course": "cog",
    "heading": "true_heading",
    "shipname": "name",
    "to_bow": "dim_bow",
    "to_stern": "dim_stern",
    "to_port": "dim_port",
    "to_starboard": "dim_starboard",
    "seqno": "sequence",
    "partno": "part_number",
    "txrx": "txrx_mode",
    "zonesize": "zone_size",
    "interval": "report_interval",
    "quiet": "quiet_time",
    "aid_type": "aton_type",
    "virtual_aid": "virtual_aton",
    "off_position": "off_position",
    "cs": "cs_unit",
    "alt": "altitude",
    "gnss": "gnss_status",
    "name_ext": "name_extension",
    "mmsiseq1": "sequence1",
    "mmsiseq2": "sequence2",
    "mmsiseq3": "sequence3",
    "mmsiseq4": "sequence4",
    "power": "power_low",
}
PER_TYPE_RENAME = {
    1: {"second": "timestamp"},
    2: {"second": "timestamp"},
    3: {"second": "timestamp"},
    9: {"second": "timestamp"},
    18: {"second": "timestamp"},
    19: {"second": "timestamp"},
    21: {"second": "timestamp"},
    5: {"month": "eta_month", "day": "eta_day", "hour": "eta_hour", "minute": "eta_minute"},
    16: {
        "mmsi1": "mmsi_a",
        "offset1": "offset_a",
        "increment1": "increment_a",
        "mmsi2": "mmsi_b",
        "offset2": "offset_b",
        "increment2": "increment_b",
    },
    20: {**{f"number{n}": f"slots{n}" for n in range(1, 5)}},
}
# pyais reports these position fields in minutes. The encoder and the schema use degrees.
PYAIS_MINUTES = {
    (17, "lat"),
    (17, "lon"),
    (22, "ne_lat"),
    (22, "ne_lon"),
    (22, "sw_lat"),
    (22, "sw_lon"),
    (23, "ne_lat"),
    (23, "ne_lon"),
    (23, "sw_lat"),
    (23, "sw_lon"),
}
# pyais reads the signed 18-bit and 17-bit position fields of type 17 as unsigned. See docs/findings.md.
PYAIS_UNSIGNED = {(17, "lat"), (17, "lon")}
SKIP = {"msg_type", "turn", "rot", "full_name", "data", "radio"}  # rot is scaled differently; data is raw bits.


def values_match(expected, actual) -> bool:
    if expected is None:
        return True
    if isinstance(expected, str) and actual is None:
        return expected == ""
    if isinstance(expected, bool) or isinstance(actual, bool):
        return bool(expected) == bool(actual)
    if isinstance(expected, float) or isinstance(actual, float):
        return math.isclose(float(expected), float(actual), rel_tol=1e-6, abs_tol=1e-6)
    if isinstance(expected, str):
        return expected == str(actual).rstrip("@ ")
    return int(expected) == int(getattr(actual, "value", actual))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=200)
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    rng = Rng(args.seed)
    mismatches: collections.Counter = collections.Counter()
    failures: collections.Counter = collections.Counter()
    collapsed: collections.Counter = collections.Counter()
    known_defects: collections.Counter = collections.Counter()
    examples: dict = {}
    for type_id, schema in MESSAGE_SCHEMAS.items():
        for layout in schema.layouts:
            for _ in range(args.count):
                raw = uniform_raw(layout, rng)
                bits = encode(type_id, layout.name, raw)
                canonical = to_canonical(type_id, layout.name, _complete(layout, raw))
                try:
                    decoded = pyais.decode(*sentences(bits, sequence_id=1)).asdict()
                except Exception as error:
                    failures[(type_id, layout.name, type(error).__name__)] += 1
                    examples.setdefault((type_id, layout.name, "error"), str(error)[:120])
                    continue
                rename = {**GLOBAL_RENAME, **PER_TYPE_RENAME.get(type_id, {})}
                for key, actual in decoded.items():
                    name = rename.get(key, key)
                    if key in SKIP or name not in canonical:
                        continue
                    if (type_id, name) in PYAIS_MINUTES and isinstance(actual, float):
                        actual = actual / 60
                    if (type_id, name) in PYAIS_UNSIGNED and canonical[name] is not None and canonical[name] < 0:
                        known_defects[(type_id, name)] += 1
                        continue
                    if isinstance(actual, enum.Enum) and canonical[name] != actual.value:
                        collapsed[(type_id, name)] += 1
                        continue
                    if not values_match(canonical[name], actual):
                        mismatches[(type_id, layout.name, name)] += 1
                        examples.setdefault((type_id, layout.name, name), (canonical[name], actual))
    print("pyais decode failures:", dict(failures) or "none")
    print("reserved enum codes that pyais maps to a default member:", dict(collapsed) or "none")
    print("negative positions that pyais reads as unsigned:", dict(known_defects) or "none")
    print("field mismatches:", len(mismatches))
    for key, count in sorted(mismatches.items()):
        print(f"  type {key[0]} {key[1]} {key[2]}: {count}  e.g. expected/actual {examples[key]}")
    raise SystemExit(1 if mismatches or failures else 0)


def _complete(layout, raw: dict) -> dict:
    """Add the fixed and spare fields that `uniform_raw` leaves out."""
    full = {f.name: 0 for f in layout.fields if f.name.startswith("spare")}
    return full | dict(layout.fixed) | raw


if __name__ == "__main__":
    main()
