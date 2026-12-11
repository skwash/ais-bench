# Library findings

Behaviors found while validating the encoder. Each item is a candidate for the accuracy, robustness, or capability pages. Each one needs a re-check against the latest release before the site publishes it.

Versions seen: pyais 3.3.1, libais 0.17.

## pyais

- It maps reserved codes of `epfd`, `ship_type`, `station_type`, and `report_interval` to a default enum member. The original code is lost.
- It reports the positions of types 17, 22, and 23 in minutes, not degrees.
- It reads the signed position fields of type 17 as unsigned. A negative longitude or latitude gives a wrong value.
- It returns `None` for an empty text field.

## libais

- It rejects a type 17 message of exactly 80 bits, which the spec allows. The decoder returns before it sets the status. It accepts type 17 only at 80 or 120+ bits, and the Python binding raises `AIS_UNINITIALIZED`.
- It rejects types 6 and 8 when the DAC and FI pair is unknown.
- It accepts type 21 at 268 bits, which is 4 bits short of the spec minimum.
