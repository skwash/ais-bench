# Library findings

Behaviors found while validating the encoder and the adapters. Each item is a candidate for the accuracy, robustness, or capability pages. Re-check each item against the latest release before the site publishes it.

Versions seen: pyais 3.3.1, libais 0.17, marlin-py 0.3.0.

## pyais

- It maps reserved codes of `epfd`, `ship_type`, `station_type`, and `report_interval` to a default enum member. The original code is lost. For example, station types 6 to 9 of type 23 become one value.
- It reads the signed position fields of type 17 as unsigned. A negative longitude or latitude gives a wrong value.
- It does not decode the radio status of type 26. The field is `None`.
- It returns `None` for an empty text field.
- It reports the positions of types 17, 22, and 23 in minutes. The documentation says so, and the adapter converts them.

## libais

- It rejects a type 17 message of exactly 80 bits, which the spec allows.
- It rejects types 6 and 8 when the DAC and FI pair is unknown. The queue drops the message and logs an error.
- It rejects a type 15 message of 110 bits, which the spec allows. It expects a 4-bit trailing spare.
- It inverts the `retransmit` flag of type 6. Type 12 reads the same bit without inversion.
- It reads the vendor ID of type 24 part B as seven characters. M.1371-5 defines a 3-character vendor, a 4-bit model, and a 20-bit serial number.
- It does not read the mother ship MMSI of an auxiliary craft in type 24 part B. It reports the bits as dimensions.
- It accepts type 21 at 268 bits, which is 4 bits short of the spec minimum.
- It sets `gnss` of type 27 to the inverse of the wire bit. The adapter inverts it.
- It joins the name and the name extension of type 21 in one string. The adapter splits it.
- The queue drops a message that fails to decode and logs the error. The caller gets no exception.
- It does not decode the radio status as one value.

## marlin-ais

- It decodes types 1, 2, 3, 5, 9, 18, 19, 21, and 24. It returns every other type as `Other` with the raw payload.
- It reads the vendor ID of type 24 part B as seven characters, like libais.
- It joins the name and the name extension of type 21 in one string. The adapter splits it.
- The streaming parser keeps at most 64 KiB. A single `feed()` call above that size loses data and raises errors. Feed smaller chunks.
- It does not expose the repeat indicator.
- It returns code 0 of the maneuver indicator and code 15 of the navigation status as not available, not as the raw code.
