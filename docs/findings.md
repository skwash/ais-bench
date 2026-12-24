# Library findings

Behaviors found while validating the encoder and the adapters. Each item is a candidate for the accuracy, robustness, or capability pages. Re-check each item against the latest release before the site publishes it.

Robustness results come from 1,680 adversarial cases, 60 for each of 28 mutations. No library crashed, hung, or leaked a built-in exception. The longest broken line was 300 KB.

Versions seen: pyais 3.3.1, libais 0.17, marlin-py 0.3.0.

## pyais

- It maps reserved codes of `epfd`, `ship_type`, `station_type`, and `report_interval` to a default enum member. The original code is lost. For example, station types 6 to 9 of type [23](https://navcen.uscg.gov/ais-messages) become one value.
- It reads the signed position fields of type 17 as unsigned. A negative longitude or latitude gives a wrong value.
- It does not decode the radio status of type 26. The field is `None`.
- It returns `None` for an empty text field.
- It reports the positions of types 17, 22, and 23 in minutes. The documentation says so, and the adapter converts them.

- It does not check the checksum by default. It returned a message for all 60 sentences with a wrong checksum.
- It returns a message for a payload with a character outside the armor alphabet, for a NUL byte in the payload, and for a payload that is too short for its message type.

## nmea_plus

Version seen: 1.1.1. `scripts/run-harness.py nmea_plus` reproduces these on `synthetic-v1`.

- `SourceDecoder#each_complete_message` matches the parts of a multipart message by the sentence type only. It does not read the sequence ID or the channel. When two messages interleave, it joins the first part of one to the second part of the other and returns the result with no error.
- It never returns a message of three or more parts.
- It skips a line that it cannot parse with no error.
- It does not check the checksum. The caller reads `all_checksums_ok?`.
- It returns the raw not-available code of `nav_status` and `maneuver`, and of some positions, speeds, and courses.
- It does not read the radio status, `altitude_sensor` of type 9, `reserved_regional` of types 18 and 19, or `regional` of type 21.
- It returns types [22](https://navcen.uscg.gov/ais-messages), 23, 25, and 26 as undefined. Its README does not list type 17, but it decodes the position of type 17.

## libais

- It rejects a type [17](https://navcen.uscg.gov/ais-messages) message of exactly 80 bits, which the spec allows.
- It rejects types 6 and 8 when the DAC and FI pair is unknown. The queue drops the message and logs an error.
- It rejects a type 15 message of 110 bits, which the spec allows. It expects a 4-bit trailing spare.
- It inverts the `retransmit` flag of type 6. Type 12 reads the same bit without inversion.
- It reads the vendor ID of type 24 part B as seven characters. M.1371-5 defines a 3-character vendor, a 4-bit model, and a 20-bit serial number.
- It does not read the mother ship MMSI of an auxiliary craft in type 24 part B. It reports the bits as dimensions.
- It accepts type 21 at 268 bits, which is 4 bits short of the spec minimum.
- It sets `gnss` of type 27 to the inverse of the wire bit. The adapter inverts it.
- It joins the name and the name extension of type 21 in one string. The adapter splits it.
- The queue drops a message that fails to decode and logs the error. The caller gets no exception.
- It does not return the radio status as one value. It returns the parts, and the adapter joins them (ITU-R M.1371).
- The Python binding does not return every part. A type 18 unit that is not carrier sense has no `sync_state`, and type 26 has no `slot_timeout`. The C++ classes hold both. The adapter leaves `radio` absent when a bit is unknown.

- It accepts a fill-bit count of 8 or 9, which is invalid. Valid counts are 0 to 5.

## marlin-ais

- It decodes types [1](https://navcen.uscg.gov/ais-class-a-reports), [2](https://navcen.uscg.gov/ais-class-a-reports), [3](https://navcen.uscg.gov/ais-class-a-reports), [5](https://navcen.uscg.gov/ais-class-a-reports), [9](https://navcen.uscg.gov/ais-messages), [18](https://navcen.uscg.gov/ais-class-b-reports), [19](https://navcen.uscg.gov/ais-class-b-reports), [21](https://navcen.uscg.gov/ais-aton-report), and [24](https://navcen.uscg.gov/ais-class-b-reports). It returns every other type as `Other` with the raw payload.
- It reads the vendor ID of type 24 part B as seven characters, like libais.
- It joins the name and the name extension of type 21 in one string. The adapter splits it.
- The streaming parser keeps at most 64 KiB. A single `feed()` call above that size loses data and raises errors. Feed smaller chunks.
- It does not expose the repeat indicator.
- It returns code 0 of the maneuver indicator and code 15 of the navigation status as not available, not as the raw code.
- A truncated sentence swallows the next valid sentence. Input `!AIVDM,1,1,,A,13u?etPv`, then a valid sentence, gives one checksum error and no message. The parser does not resynchronize at the next `!`.
- It returns the raw payload as `Other` for a truncated message of a type that it does not decode. It does not check the length of those types.

## Binary messages and strict bit counts

The Binary messages page of the site shows the data behind these items. Numbers below come from `results/2026-q4-r3`.

- libais (Python) decodes few type 8 and type 6 messages of `synthetic-v1`: 45 of 2,748 and 10 of 1,326. The queue drops the rest with no record. The C++ harness gives an error for the same messages (`AIS_ERR_BAD_BIT_COUNT` or no message). The C++ classes reject a payload whose bit count does not fit the DAC and FI pair.
- libais drops a type 8 message with DAC 200 and FI 55, which its C++ classes decode. This was observed on real traffic. `synthetic-v1` has FI 0 to 40 only, so this run holds no number for it.
- libais drops some type 21 messages that carry a name extension, which its C++ classes decode. This was also observed on real traffic. In `synthetic-v1`, libais decodes all 6,627 type 21 messages, 895 of them with an extension, and the adapter splits the name.
- libais rejects many short type 5, 24, and 20 payloads with a bit-count error. pyais and marlin accept them. The completeness result of the next run with `private-a` and `vernon-2016` holds the numbers. This run has no completeness files.
- The Python binding drops messages that the C++ harness reports as errors. The scorer shows the difference as `dropped` against `error`.
- `ais-nmea-decoder` joins the name and the name extension of type 21 (594 of 594 decoded messages with an extension in the as-is run). The adapter cannot split them, so the name field is wrong.

## Process crashes

- libais 0.17 ends the process with a segmentation fault on some type [8](https://navcen.uscg.gov/ais-binary-broadcast-message8) messages with DAC 1 and FI 26. The decoded `currents` list holds invalid memory, so the crash comes when the program reads the result. Two messages of the 200,000-message synthetic dataset trigger it. `ais-bench decode` runs the adapter in a child process, records the crash as an error at that line, and continues after it.

