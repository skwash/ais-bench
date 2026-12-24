# Input handling

This page records how each library handles its input: NMEA tag blocks, checksums, damaged data, and options that make a library stricter or more tolerant. The facts come from the library source and from short experiments. The benchmark robustness run (`results/2026-q4-r4/*.robustness.json`, 28 mutations, 100 cases each) shows the measured effect.

The same facts are in the `[input_handling]` table of each `libraries/<name>.toml` file.

## Versions

| Library          | Version | Source read                                                       |
|------------------|---------|-------------------------------------------------------------------|
| pyais            | 3.3.1   | `envs/pyais` (installed package)                                  |
| libais-py        | 0.17    | `envs/libais` (Python package and C++ extension)                  |
| libais           | 0.17    | `native/libais/build/libais-0.17/src/libais` (C++ sources)        |
| marlin-py        | 0.3.0   | `envs/marlin` (package, stubs, README)                            |
| marlin           | 0.3.0   | crates `marlin-ais` and `marlin-nmea-envelope` 0.3.0 (crates.io) |
| ais-nmea-decoder | 2.1.3   | `harnesses/node/node_modules/ais-nmea-decoder`                    |
| aisparser        | 0.1.2   | `harnesses/node/node_modules/aisparser`                           |
| nmea_plus        | 1.1.1   | `harnesses/ruby/vendor/bundle`                                    |

## Layers

A result depends on the layer that does the work. Three layers exist.

- The library itself: a parser, an assembler or queue, and a decoder.
- The benchmark adapter. It feeds lines to the library and does not change them. The Python, Node, and Ruby adapters add no checks in the default run.
- The harness reassembler. The compiled harnesses `libais` and `marlin` (`native/`) have their own small reassembler. It strips tag blocks, checks the checksum, joins fragments, and calls the decoder. For these two runs, the behavior in the benchmark is the behavior of the harness, not of the library. The library assemblers (libais `VdmStream`, marlin `AisFragmentParser`) behave differently where this page says so.

## How the experiments were done

Each experiment feeds one to three lines to the library and records the outcome. The base sentence is a valid type 1 message, `!AIVDM,1,1,,A,15M67FC000G?ufbE`FepT@3n00Sa,0*5F`. The multipart cases use a valid type 5 message in two fragments. The compiled harnesses read the lines from standard input (`--dataset - --records /dev/stdout`). The marlin crate path uses `--assembler crate`. The experiment scripts are not part of the repository. The evidence column quotes their one-line output.

## pyais

Version 3.3.1. The pyais stream classes (`IterMessages`) skip a bad line and never raise.

| Aspect                   | Behavior                                                                                                                                                              | Evidence                                                                                                     |
|--------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------|
| Tag block, single        | Parsed. The tag block is attached to the sentence. It is parsed on demand: call `tag_block.init()`. Fields: `c`, `s`, `d`, `n`, `r`, `t`, `g`.                      | `messages.py` lines 190-216, 371-412. Test: `tag_block.init(); receiver_timestamp=1671533231, source_station=ABC, is_valid=True` |
| Tag block, bad checksum  | The message is decoded. `tag_block.is_valid` is `False`. Fields in the block are still read.                                                                          | Test: `badtagchk valid? False 1671533231`                                                                    |
| Tag block, multipart     | Each fragment can carry a tag block. Assembly uses the AIVDM fields, so the message joins as usual. A `TagBlockQueue` (`tbq=`) joins fragments by `g` as a side channel. | `stream.py` lines 62-107, 148. Test: `multi tag, no tbq` gives one joined message                            |
| Checksum default         | Not enforced. The checksum is computed on demand and exposed as `message.is_valid`.                                                                                   | `messages.py` lines 531-590. Test: `badchk` gives a message, `is_valid False`                                |
| Checksum option          | `decode(..., error_if_checksum_invalid=True)` raises `InvalidNMEAChecksum`. The default is `False`. The stream classes have no such option.                           | `decode.py` lines 13-24, 50-78. Test: `decode strict exc InvalidNMEAChecksum`                                |
| Checksum, missing        | Accepted. The checksum field is read as -1, so `is_valid` is `False`.                                                                                                 | `util.py` lines 342-366. Test: `nochk` gives a message                                                       |
| Checksum, lowercase      | Accepted (`int(x, 16)`). `is_valid` is `True`.                                                                                                                        | Test: `lowerchk` gives a message                                                                             |
| Truncated payload        | Decoded. Fields past the end are `None`. No error.                                                                                                                    | Test: `decode trunc MessageType1(... lon=None, lat=None ...)`. Robustness: 100 of 100 `truncated_payload` accepted |
| Wrong fill bits          | A count above 5 skips the line. A count from 0 to 5 is not compared with the payload length.                                                                          | `messages.py` line 692. Test: `fill 6 []`, `fill 9 []`                                                       |
| Bad armor character      | Decoded, with no error. Robustness: 98 of 100 accepted.                                                                                                               | Robustness `invalid_armor_char`; `armor` test gives message type 1                                           |
| Non-AIS, empty, garbage  | Skipped silently. `decode()` raises `UnknownMessageException` or `InvalidNMEAMessageException`.                                                                       | `stream.py` lines 159-169 ("Be gentle and just skip invalid messages"). Test: `garbage []`                   |
| Fragments                | A fragment out of order, an orphan, or a count mismatch is dropped silently. A new fragment 1 replaces an open partial.                                               | `stream.py` lines 186-198. Test: `orphan 2 []`, `out of order []`                                            |
| Repair or tolerance      | None beyond the checksum option and `IterMessages.from_strings(ignore_encoding_errors=)`. No padding, no length policy.                                               | `stream.py` lines 222-240                                                                                    |

## libais-py

Version 0.17, with `ais.nmea_queue.NmeaQueue`. The queue never raises. The logger named `ais` receives the drops. The adapter sets it to `CRITICAL`.

| Aspect                  | Behavior                                                                                                                                                                                                                      | Evidence                                                                                          |
|-------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------|
| Tag block, single       | Parsed. Result `matches` hold `time` (c), `rcvr` (s), `group` (g), `line_num` (n), `dest` (d), `quality` (q), `rel_time` (r), `text` (t), `text_date` (T). A block with another field letter is not decoded.                    | `tag_block.py` lines 30-100. Test: `tag [('decoded id=1', 'TAGB', [1671533231], [('ABC', None)])]` |
| Tag block, bad checksum | The line is returned undecoded (a text entry). The tag checksum check ignores hex case.                                                                                                                                       | `tag_block.py` lines 60-92. Test: `tag badchk text-passthrough`; `tag lower` decoded               |
| Tag block, multipart    | Needs `g:part-total-id` in each tag block. With `g`, the group joins: `multi tag with g` decoded id=5. Without `g`, each fragment is an undecoded entry and the log says "Multi-line message?". A tag block on the first fragment only breaks the join. | `tag_block.py` lines 123-200. Tests: `multi tag no g` two text entries; `multi tag only first []`   |
| Checksum default        | Enforced. A mismatch is not an error: the line becomes an undecoded entry (`line_type BARE`, no `decoded` key). The adapter then sees no message.                                                                             | `vdm.py` lines 108-125, 156-170. Test: `badchk text-passthrough`                                  |
| Checksum option         | None in `NmeaQueue`. The deprecated `ais.stream.decode()` and `normalize()` have `validate_checksum` (default `True`), `pass_invalid_checksums` (default `False`), and an `errorcb` callback.                                  | `stream/__init__.py` lines 148-200. Test: `bad pass` decodes, `bad novalidate` decodes             |
| Checksum, missing       | The line is a text entry, not decoded.                                                                                                                                                                                        | `nmea.py` line 28. Test: `nochk TEXT`                                                              |
| Checksum, lowercase     | The line is recognized as a VDM line but not decoded, because the VDM pattern accepts uppercase hex only. The tag-block pattern accepts both cases. The comment in `nmea.py` says lowercase is allowed. It is not, for plain VDM lines. | `vdm.py` line 85. Test: `lowerchk text-passthrough`                                               |
| Truncated payload       | Dropped. The log says `AIS_ERR_BAD_BIT_COUNT`. The caller gets nothing.                                                                                                                                                       | Test: `trunc []`                                                                                  |
| Wrong fill bits         | A count that makes the bit count wrong is dropped with `AIS_ERR_BAD_BIT_COUNT`. Robustness: 4 of 100 `invalid_fill_bits` accepted.                                                       | Test: `fill 6 []`, `fill 7 []`, `fill 9 []`                                                       |
| Bad armor character     | The VDM pattern does not match, so the line is an undecoded entry. The C++ decoder alone raises `DecodeError: AIS_ERR_BAD_NMEA_CHR`.                                                                                           | Test: `armor undecoded`; `ais.decode('...S~', 0)` raises                                          |
| Non-AIS, empty, garbage | Returned as text entries (`TEXT`). A valid non-AIS NMEA line is returned undecoded.                                                                                                                                           | Test: `garbage` four text entries                                                                 |
| Fragments               | An orphan, an out-of-order fragment, or a fragment 1 that overwrites an open group is dropped and logged. A duplicate fragment 1 resets the group.                                                                            | `vdm.py` lines 186-215. Tests: `orphan2 []`, `out-of-order []`, `dup first` decoded                |
| Repair or tolerance     | None in `NmeaQueue`. Only the deprecated `ais.stream` module has options (removal planned for 1.0). The C++ decoder has no option.                                                                                            | `stream/__init__.py` lines 8-14 (deprecation warning)                                             |

## marlin-py

Version 0.3.0. Python bindings for `marlin-ais` and `marlin-nmea-envelope`. The adapter uses `AisParser.streaming()`, `feed()`, and `next_message()`.

| Aspect                  | Behavior                                                                                                                                                                  | Evidence                                                                                                   |
|-------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------|
| Tag block, single       | Accepted and ignored. `AisMessage` has no tag field. The envelope module (`marlin.envelope.parse`) keeps the raw block bytes in `RawSentence.tag_block`.                  | `marlin-nmea-envelope` `sentence.rs`. Test: `tag [PositionReportA]`; `envelope.parse(...).tag_block == b'c:1,s:ABC'` |
| Tag block, bad checksum | Decoded. The tag checksum is advisory (ADR-0006).                                                                                                                          | Envelope README. Test: `tag badchk [PositionReportA]`                                                       |
| Tag block, multipart    | The tag blocks are ignored. Fragments join by channel and sequence ID. The `g` group is not used.                                                                         | Test: `multi tag g`, `multi tag nog` both decoded type 5                                                    |
| Checksum default        | Enforced by the envelope layer. A mismatch raises `AisError("envelope error: checksum mismatch: ...")` from `next_message()`.                                              | `marlin-nmea-envelope` `error.rs`. Test: `badchk AisError`                                                 |
| Checksum option         | None.                                                                                                                                                                     | Stubs: `marlin/ais/__init__.pyi` `AisParser`                                                               |
| Checksum, missing       | No error. The parser waits for more bytes. The unfinished line fuses with the next line, and the next good line then fails with a checksum error.                          | Test: `nochk []`; `nochk then good ['AisError: ... checksum mismatch']`                                    |
| Checksum, lowercase     | Accepted. `EnvelopeError` documents that hex case is ignored.                                                                                                             | Test: `lowerchk [PositionReportA]`                                                                         |
| Truncated payload       | `AisError: payload too short for the chosen decoder` when the payload is below the floor of its type.                                                                     | Test: `trunc AisError`. A type that marlin does not decode is not length-checked (`Other`)                  |
| Wrong fill bits         | `AisError: invalid fill-bits count 6 (must be 0..=5)`.                                                                                                                    | Test: `fill 6`, `fill 9`                                                                                   |
| Bad armor character     | `AisError: invalid armor character 0x7e`.                                                                                                                                  | Test: `armor bad`                                                                                          |
| Non-AIS, empty, garbage | Text and empty lines are skipped with no error. A valid non-AIS NMEA line gives `AisError: not an AIS encapsulation sentence`. Leading junk before `!` is skipped.        | Test: `garbage` one error for the `$GPGGA` line. Leading garbage decoded                                   |
| Fragments               | An orphan or out-of-order fragment raises `ReassemblyError`. At most 16 partials stay open (the oldest is evicted).                                                       | Test: `orphan2`, `out-of-order` raise `ReassemblyError`; `reassembly.rs` lines 65, 176                      |
| Error handling mode     | `next_message()` raises. `for m in parser` skips errors. `parser.iter(strict=True)` raises on the first error.                                                            | Test: `iter(strict=True) exc AisError`; default iteration returns the good message                         |
| Other options           | `streaming(max_size=, timeout_ms=, clock=)`: buffer size (default 64 KiB) and the age limit of open partials. An overflow raises `AisError` and the parser continues.     | Test: `max_size 64 ['envelope error: streaming buffer overflowed ...', 'PositionReportA']`                  |
| Repair or tolerance     | None released. See the unmerged proposal below.                                                                                                                           |                                                                                                            |

## libais

The C++ core of libais 0.17. The benchmark harness `native/libais/ais_bench_libais.cpp` links the library sources (not the Python binding). The harness has its own reassembler. The library classes `VdmStream` and `NmeaSentence` are not used by the harness.

| Aspect                  | Behavior in the benchmark (harness)                                                                                          | Behavior in the library assembler (`VdmStream`)                                                          | Evidence                                                                     |
|-------------------------|------------------------------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------|
| Tag block               | A leading `\...\` block is skipped. No field is read. A block with no closing backslash drops the line. Its checksum is not checked. | Not accepted. The line must start with `!`, so `AddLine` returns false.                                | Harness lines 120-126. `vdm.cpp` line 162. Tests: `tag block`, `tag block bad checksum` decoded |
| Tag block, multipart    | Ignored. Fragments join by sequence ID and channel, so a tag block with no `g` still joins.                                   | Not accepted.                                                                                            | Test: `multipart + tag no g` decoded type 5                                  |
| Checksum default        | Enforced. A mismatch drops the line with no record.                                                                          | Enforced (`ValidateChecksum`). `NmeaSentence::Create` returns null.                                      | Harness lines 127-137. `vdm.cpp` lines 71-93, 171. Test: `bad checksum []`   |
| Checksum option         | None.                                                                                                                        | None.                                                                                                    |                                                                              |
| Checksum, missing       | Dropped, no record.                                                                                                          | Rejected.                                                                                                | Test: `no checksum []`                                                       |
| Checksum, lowercase     | Accepted (`strtol`).                                                                                                         | Accepted (`std::stoi`, base 16). The function needs exactly two characters after the star.               | Test: `lowercase checksum` decoded                                           |
| Text after checksum     | Ignored: the message is decoded.                                                                                             | Rejected (more than two characters after the star).                                                      | Test: `trailing text after checksum` decoded in the harness                  |
| Truncated payload       | The decoder gives `DecodeError: AIS_ERR_BAD_BIT_COUNT`. The record is an error.                                              | The same decoder is called.                                                                              | Test: `truncated payload`                                                    |
| Wrong fill bits         | A count above 5 drops the line, no record. A count from 0 to 5 reaches the decoder. It checks the bit count per class.       | `fill_bits` outside 0-5 returns null.                                                                    | `vdm.cpp` lines 160-215. Test: `fill 6 []`                                   |
| Bad armor character     | `DecodeError: AIS_ERR_BAD_NMEA_CHR`.                                                                                         | Same decoder.                                                                                            | `ais_bitset.cpp` lines 31-38. Test: `bad armor` error                        |
| Non-AIS, empty, garbage | Skipped, no record.                                                                                                          | `AddLine` returns false.                                                                                 | Test: `garbage lines []`                                                     |
| Fragments               | An orphan or out-of-order fragment is dropped. A wrong order also drops the open partial.                                    | Dropped. A new fragment 1 clears the open group.                                                         | Harness lines 150-175. `vdm.cpp` lines 310-345                               |
| Repair or tolerance     | None.                                                                                                                        | None. No policy option exists in `vdm.h` or `ais.h`.                                                     |                                                                              |

## marlin

The Rust crates `marlin-ais` and `marlin-nmea-envelope` 0.3.0. The harness `native/marlin/src/main.rs` has two assemblers. The default is the harness reassembler. With `--assembler crate`, it uses `AisFragmentParser<Streaming>`, the same path as marlin-py.

| Aspect                  | Behavior in the benchmark (harness reassembler)                                                                              | Behavior in the crate (`AisFragmentParser`)                                                                  | Evidence                                                                       |
|-------------------------|------------------------------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------|
| Tag block               | A leading `\...\` block is skipped. No field is read. A block with no closing backslash drops the line.                      | Accepted. The envelope keeps the raw bytes in `RawSentence.tag_block`. `marlin-ais` does not read them. A tag block not followed by a sentence is discarded. | `main.rs` lines 108-111. `streaming.rs` lines 130-192. Tests: `tag block` decoded in all three runs |
| Tag block, bad checksum | Decoded.                                                                                                                     | Decoded. The tag checksum is advisory (ADR-0006).                                                            | Test: `tag block bad checksum` decoded                                         |
| Tag block, multipart    | Ignored. Fragments join by sequence ID and channel.                                                                          | The same.                                                                                                    | Test: `multipart + tag g`, `multipart + tag no g` decoded type 5               |
| Checksum default        | Enforced. A mismatch drops the line with no record.                                                                          | Enforced. A mismatch gives `EnvelopeError::ChecksumMismatch { expected, found }` as `AisError::Envelope`.    | Test: `bad checksum []` (harness), `AisError: ... checksum mismatch` (crate)   |
| Checksum option         | None.                                                                                                                        | None. `RawSentence::checksum_ok` is always true for an `Ok` result and is "reserved for future lax modes".   | `sentence.rs`                                                                  |
| Checksum, missing       | Dropped, no record.                                                                                                          | No result. The parser waits for more bytes. The unfinished line fuses with the next line.                    | Test: `no checksum []` in both                                                 |
| Checksum, lowercase     | Accepted.                                                                                                                    | Accepted (documented in `EnvelopeError::InvalidChecksumDigits`).                                              | Test: `lowercase checksum` decoded                                             |
| Text after checksum     | Ignored.                                                                                                                     | Ignored. Leading junk before `!` is skipped.                                                                  | Tests: `trailing text`, `leading garbage` (crate only) decoded                 |
| Truncated payload       | `AisError: payload too short for the chosen decoder`.                                                                        | The same.                                                                                                    | Test: `truncated payload`                                                      |
| Wrong fill bits         | A count above 5 drops the line, no record.                                                                                   | `AisError::InvalidFillBits(6)`.                                                                              | Test: `fill 6 []` (harness), `invalid fill-bits count 6` (crate)               |
| Bad armor character     | `AisError: invalid armor character 0x7e`.                                                                                    | The same.                                                                                                    | Test: `armor`                                                                  |
| Non-AIS, empty, garbage | Skipped, no record.                                                                                                          | A valid non-AIS NMEA line gives `AisError::NotAnAisSentence`. Text and empty lines are skipped.              | Test: `garbage lines`                                                          |
| Fragments               | An orphan or out-of-order fragment is dropped, no record.                                                                    | `AisError::ReassemblyOutOfOrder`. The oldest partial is evicted at 16 open partials. Optional age limit.     | `reassembly.rs` lines 65, 176. Test: `orphan fragment 2`, `out of order`       |
| Repair or tolerance     | None.                                                                                                                        | None released. Resource limits only: `AisReassembler::with_max_partials`, `with_timeout_ms`, `Streaming::with_capacity`. | `parser.rs` lines 46-72                                                        |

## ais-nmea-decoder

Version 2.1.3. `new AisDecoder().parse(line)` never throws. It returns an object with `status` of `decoded`, `pending`, or `error`.

| Aspect                  | Behavior                                                                                                                                                              | Evidence                                                                                       |
|-------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------|
| Tag block               | Not supported. The line must have `!` as its first character. Any tag block gives `error`: "Sentence is invalid or fails checksum." The same holds on each fragment.   | `dist/index.js` lines 584-587, 330-334. Tests: `tag block`, `multipart + tag g` error           |
| Checksum default        | Enforced. A mismatch gives `error`: "Sentence is invalid or fails checksum."                                                                                          | `dist/index.js` line 591. Test: `bad checksum error`                                           |
| Checksum option         | None. The options are `enableLogging`, `mapPropertyNames`, `propertyMap`.                                                                                             | README, Options section                                                                        |
| Checksum, missing       | `error` (same text).                                                                                                                                                  | Test: `no checksum error`                                                                      |
| Checksum, lowercase     | Accepted (`toUpperCase()` on both sides).                                                                                                                              | Test: `lowercase checksum decoded`                                                             |
| Text after checksum     | Ignored (only two characters after the first star are read).                                                                                                          | Test: `trailing after checksum decoded`                                                        |
| Truncated payload       | Decoded. Bits past the end read as zero. A truncated type 18 gave `lat 0.00079, utc 0`. Robustness: 97 of 100 accepted.                                               | Test: `truncated payload decoded mtype=1`                                                      |
| Wrong fill bits         | Not read. The decoder ignores the fill field, so counts of 6 and 9 decode. Robustness: 95 of 100 accepted.                                                            | Test: `fill 6`, `fill 9` decoded                                                               |
| Bad armor character     | `error`: "Payload contains invalid character."                                                                                                                         | `dist/index.js` lines 201-202. Test: `bad armor`                                               |
| Non-AIS, empty, garbage | `error` with a text: "Sentence is empty or spaces.", "Sentence is invalid or fails checksum.", "Invalid message prefix: ..." A talker other than `AI` (for example `BS`) is an error. | Test: `garbage`, `BS talker`                                                                  |
| Fragments               | Two-part messages only. A fragment 2 with no part 1 gives `error`. Part 2 must match part 1 in prefix, sequence ID, and channel, and arrive within 3 seconds. A count other than 1 or 2 is an error. | `dist/index.js` lines 356-395. Test: `orphan 2`, `out of order`                                |
| Repair or tolerance     | None.                                                                                                                                                                 |                                                                                                |

## aisparser

Version 0.1.2. `new AisParser(options).parse(line)` returns a result. `result.valid` is `VALID`, `INCOMPLETE`, `UNSUPPORTED`, or `INVALID`. Fields decode on demand, and a getter can throw.

| Aspect                  | Behavior                                                                                                                                                                         | Evidence                                                                                          |
|-------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------|
| Tag block               | Not supported. The sentence is split on commas. A tag block with a comma gives `INVALID` (count is not 7). One without a comma gives `UNSUPPORTED` ("not a supported AIS message"). | `AisParser.js` lines 80-105. Tests: `tag block INVALID`, `multipart + tag g UNSUPPORTED`          |
| Checksum default        | Not checked (`checksum` is false). A bad checksum still gives `VALID`.                                                                                                           | `AisParser.js` lines 75-81. Test: `bad checksum VALID`                                            |
| Checksum option         | `{ checksum: true }` in the constructor, or in the second argument of `parse()` (it overrides the constructor). The static `AisParser.checksumValid()` is public. `parseArray()` skips the check. | README, API section. Test: `parse(..., {checksum: false})` on a bad line gives `VALID`            |
| Checksum, enabled       | A mismatch gives `INVALID`: "Invalid checksum in message". The check needs a known talker, uppercase hex, and nothing after the two digits.                                      | `AisParser.js` lines 52-81. Tests: `checksum:true` rows                                           |
| Checksum, missing       | Default: `VALID`. Enabled: `INVALID`.                                                                                                                                            | Test: `no checksum`                                                                               |
| Checksum, lowercase     | Default: `VALID`. Enabled: `INVALID` (exact string compare).                                                                                                                      | Test: `lowercase checksum`                                                                        |
| Text after checksum     | The comma count is wrong, so `INVALID` in both modes.                                                                                                                             | Test: `trailing after checksum INVALID`                                                           |
| Truncated payload       | `INVALID` ("invalid bitcount for type CNB msg") for a type 1 message. For a truncated type 18, `valid` is `INVALID` and the getter throws. Robustness: 14 of 100 accepted.       | Tests: `truncated payload`, type 18 getter `THROW`                                                |
| Wrong fill bits         | Accepted. Only the first character of the last field is read. A count of 6 or 9 gives `VALID`. The bit count check fails only when the count is larger than the payload. Robustness: 61 of 100 accepted. | `AisParser.js` line 91. Test: `fill 6`, `fill 9` VALID                                           |
| Bad armor character     | `VALID` at parse time. The getter that reads the bad character throws a string (`AisBitField.parse() invalid character encountered`). Other getters work.                       | `AisBitField.js` lines 78-100. Test: getter `THROWS string`                                       |
| Non-AIS, empty, garbage | `INVALID` (comma count) or `UNSUPPORTED`. `parse()` does not throw.                                                                                                               | Test: `garbage INVALID`                                                                           |
| Fragments               | Joined by sequence ID. An orphan, a skipped part, or a repeated part 1 gives `INVALID`. A part other than the last with a non-zero pad is `UNSUPPORTED`.                         | `AisParser.js` lines 105-150. Test: `orphan 2`, `out of order`                                   |
| Repair or tolerance     | The checksum switch only. No padding, no length policy.                                                                                                                          |                                                                                                   |

## nmea_plus

Version 1.1.1. `NMEAPlus::SourceDecoder#each_complete_message` reads a stream and yields each complete message. `message.ais` gives the payload object, and each reader decodes its field when the code calls it.

| Aspect              | Behavior                                                                                                                                                      | Evidence                                  |
|---------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------------------------------------|
| Tag block           | Not supported. The line is a parse error, and the stream reader skips it.                                                                                      | Test: `tag block` gives no message         |
| Checksum default    | Parsed and reported. A bad checksum still gives a message. `checksum_ok?` and `all_checksums_ok?` are false.                                                   | `message/base.rb`. Test: `bad checksum`    |
| Checksum option     | None on the reader. The caller checks `all_checksums_ok?`. The `enforce` run of the harness does this.                                                         |                                           |
| Checksum, missing   | Parse error, so no message.                                                                                                                                    | Test: `no checksum`                        |
| Checksum, lowercase | Accepted.                                                                                                                                                      | Test: `lowercase checksum`                 |
| Damaged line        | Text after the checksum, leading noise, an empty line, and garbage give no message and no error. `throw_on_parse_fail` (default false) makes them raise.       | `nmea_plus.rb`, `each_message`             |
| Truncated payload   | A message with wrong or nil fields.                                                                                                                            | Test: `truncated payload`                  |
| Fill bits, armor    | A fill count of 9 and a character outside the armor alphabet give a message.                                                                                   | Tests: `fill bits 9`, `bad armor char`     |
| Empty payload       | `message.ais` raises `NoMethodError`.                                                                                                                          | Test: `empty payload`                      |
| Fragments           | Matched by the sentence type (`AIVDM`) only, not by sequence ID or channel. Interleaved messages are spliced. A message of 3 or more parts is never complete. | `each_complete_message`, `add_message_part` |
| Repair or tolerance | None.                                                                                                                                                          |                                           |

## Unmerged proposal: payload length policy for marlin

This section describes work that is not released and not merged. The pull request is [jkr78/marlin#10](https://github.com/jkr78/marlin/pull/10), "Add a payload length policy and per-message corrections to marlin-ais". The maintainer of this benchmark wrote it (see Disclosure in `README.md`). It was open on 2026-12-23. It depends on [#2](https://github.com/jkr78/marlin/pull/2) and [#4](https://github.com/jkr78/marlin/pull/4), which were also open. The benchmark does not use this code. marlin 0.3.0 does not have these options.

Why it exists: marlin rejects a payload shorter than the minimum of its type, and it ignores extra bits with no signal. The caller cannot choose, and cannot see what the decoder did.

| Item                                       | What it adds                                                                                                                                                                                                                                  |
|--------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `AisDecodeOptions`                         | A builder with `with_short_payload()` and `with_long_payload()`. Used by `decode_message_with`, `decode_with`, and `AisFragmentParser::with_options`, `options()`, `set_options()`. The default decodes as before.                              |
| `ShortPayload::Reject` (default)           | A payload below the floor of its type fails.                                                                                                                                                                                                  |
| `ShortPayload::Pad { max_bits }`           | Appends zero bits up to the floor when at most `max_bits` are missing (for example 6 for one lost armor character). It never pads below the 38 identity bits (40 for type 24).                                                                |
| `LongPayload::Accept` (default)            | Decodes and ignores the bits past the ceiling of the type.                                                                                                                                                                                    |
| `LongPayload::Reject`                      | Fails with the new `AisError::PayloadAboveCeiling { msg_type, ceiling_bits, total_bits }`.                                                                                                                                                    |
| `AisMessage::corrections`                  | A list on every message, under every policy: `PaddedShort { floor_bits, total_bits }` and `IgnoredTrailing { ceiling_bits, total_bits }`. An empty list does not allocate. `AisMessage` is `#[non_exhaustive]`, so the new field is not a breaking change.                      |
| `AisError::PayloadBelowFloor`              | A structured error with `msg_type`, `floor_bits`, and `total_bits`, in place of the generic `PayloadTooShort` where the type is known.                                                                                                         |
| Python                                     | `AisDecodeOptions(short_payload=ShortPayload.Pad(6), long_payload=LongPayload.REJECT)` as `options=` of `AisParser.one_shot` and `AisParser.streaming`. `msg.corrections`. `AisError.variant`, `msg_type`, `total_bits`, `floor_bits`, `ceiling_bits`. |

A floor and ceiling table sets the limits for each type (for example type 5: 420 to 424 bits, type 21: 272 to 360 bits). The pull request reports that a 162-bit type 18 payload decodes under `Pad { max_bits: 6 }`.

## Comparison

### Summary

| Library          | Tag blocks                | Checksum default        | Checksum option                              | Damaged input, what the caller sees                       | Repair or tolerance option                         |
|------------------|---------------------------|-------------------------|----------------------------------------------|-----------------------------------------------------------|----------------------------------------------------|
| pyais            | Parsed (lazy)             | Reported (`is_valid`)   | `error_if_checksum_invalid` (`decode()` only) | Silent skip for bad lines. Truncated data decodes.        | Checksum option only                               |
| libais-py        | Parsed (`NmeaQueue`)      | Enforced, silent        | None (deprecated `ais.stream` has options)   | Undecoded entry or silent drop. No exception.             | Deprecated `ais.stream` only                       |
| marlin-py        | Ignored                   | Enforced, raises        | None                                         | `AisError` or `ReassemblyError`. Iteration skips them.    | `iter(strict)`. Unreleased: PR 10 length policy.    |
| libais (C++)     | Ignored (harness)         | Enforced (harness)      | None                                         | Harness drops lines. Decoder gives error status.          | None                                               |
| marlin (Rust)    | Ignored (harness)         | Enforced (harness, crate) | None                                       | Harness drops lines. Crate returns typed `AisError`.      | None released. Unreleased: PR 10 length policy.     |
| ais-nmea-decoder | Error                     | Enforced, error result  | None                                         | `status: 'error'` with a text. Truncated data decodes.    | None                                               |
| aisparser        | Error                     | Ignored (default)       | `checksum` (default false)                   | `valid` of `INVALID` or `UNSUPPORTED`. Getters can throw. | Checksum switch only                               |
| nmea_plus        | Error, silent             | Reported (`checksum_ok?`) | None (the caller checks)                   | Silent skip for bad lines. Truncated data decodes.        | None                                               |

### Outcome per case

Each cell is the outcome for one input. "msg" means a decoded message. "drop" means no result and no error. "undec." means an entry with no decoded message. "err" means an error object or exception. The `aisparser` column shows the default, then the `checksum: true` result after a slash where it differs.

| Case                              | pyais        | libais-py    | marlin-py  | ais-nmea-decoder | aisparser          | libais harness | marlin harness | marlin crate | nmea_plus          |
|-----------------------------------|--------------|--------------|------------|------------------|--------------------|----------------|----------------|--------------|--------------------|
| Valid sentence                    | msg          | msg          | msg        | msg              | msg                | msg            | msg            | msg          | msg                |
| Bad checksum                      | msg          | undec.       | err        | err              | msg / err          | drop           | drop           | err          | msg                |
| Missing checksum                  | msg          | undec.       | drop (1)   | err              | msg / err          | drop           | drop           | drop (1)     | drop               |
| Lowercase checksum                | msg          | undec.       | msg        | msg              | msg / err          | msg            | msg            | msg          | msg                |
| Text after checksum (`,x`)        | msg          | msg (2)      | msg        | msg              | err                | msg            | msg            | msg          | drop               |
| Leading junk before `!`           | drop         | undec.       | msg        | err              | err                | drop           | drop           | msg          | drop               |
| Tag block                         | msg + fields | msg + fields | msg        | err              | err                | msg            | msg            | msg          | drop               |
| Tag block, bad tag checksum       | msg          | undec.       | msg        | err              | err                | msg            | msg            | msg          | drop               |
| Multipart, tag block with `g`     | msg          | msg          | msg        | err              | err                | msg            | msg            | msg          | drop               |
| Multipart, tag block without `g`  | msg          | undec. (3)   | msg        | err              | err                | msg            | msg            | msg          | drop               |
| Truncated payload                 | msg (empty fields) | drop   | err        | msg (zero bits)  | err                | err            | err            | err          | msg (wrong fields) |
| Fill bits 6                       | drop         | drop         | err        | msg              | msg                | drop           | drop           | err          | msg                |
| Bad armor character               | msg          | undec.       | err        | err              | msg (4)            | err            | err            | err          | msg                |
| Non-AIS NMEA line                 | drop         | undec.       | err        | err              | err                | drop           | drop           | err          | drop               |
| Text or empty line                | drop         | undec.       | drop       | err              | err                | drop           | drop           | drop         | drop               |
| Orphan fragment 2                 | drop         | drop         | err        | err              | err                | drop           | drop           | err          | drop               |
| Fragments out of order            | drop         | drop         | err        | err, then pending | err, then incomplete | drop         | drop           | err          | drop               |

1. The unfinished line fuses with the next line. The next good line then fails with a checksum error.
2. `NmeaQueue` reads `...*5F,x` as the USCG metadata format and decodes it.
3. Each fragment is an undecoded entry, and the log says "Multi-line message?".
4. `valid` is `VALID`. The getter that reads the bad character throws a string. Other getters work.

### Robustness run

The measured outcomes below come from `results/2026-q4-r4/*.robustness.json` (100 cases per mutation). A "false accept" means the library returned a message for input that it should reject. The aisparser column is the default run (`checksum: false`).

| Mutation (expected)               | pyais | libais-py | marlin-py | ais-nmea-decoder | aisparser |
|-----------------------------------|-------|-----------|-----------|------------------|-----------|
| `bad_checksum` (reject)           | 100 false accept | 0 | 0 | 0 | 100 false accept |
| `truncated_payload` (reject)      | 100 false accept | 0 | 3 | 97 | 14 |
| `invalid_fill_bits` (reject)      | 0 | 4 | 0 | 95 | 61 |
| `invalid_armor_char` (reject)     | 98 | 0 | 0 | 0 | 18 |
| `nul_bytes` (reject)              | 100 | 0 | 0 | 0 | 18 |
| `truncated_then_valid` (recover)  | recovers | recovers | 93 lost | recovers | recovers |
| `other_talker` (recover)          | recovers | recovers | recovers | 93 lost | 63 lost |

The `aisparser-checksum` run rejects all 100 `bad_checksum` cases and has the same results as the default for the other mutations. The compiled harnesses have no robustness run. `nmea_plus` was added after this run, so the table has no column for it.

## What is not configurable

- No library lets the caller ask for repair of a damaged checksum, fragment, or armor character.
- No released library has a padding or length policy. The only one is the unmerged marlin proposal above.
- libais (C++), ais-nmea-decoder, and nmea_plus have no option that changes how they treat damaged input.
- Only aisparser (`checksum`), pyais (`error_if_checksum_invalid` in `decode()`), and the deprecated libais `ais.stream` module (`validate_checksum`, `pass_invalid_checksums`) let the caller change checksum handling.

## What was not verified

- The upstream web documentation of each library was not fetched. The statements come from the installed source and the packaged README files.
- The libais C++ sources are the 0.17 sdist. The `VdmStream` behavior comes from reading the code. The compiled harness does not call `VdmStream`, so no run of it exists here.
- pyais `TagBlockQueue` was run only in the two-fragment case with `g`.
- The tag block cases use one `c`/`s` tag block and one `g` tag block. Other NMEA 4.10 fields (`n`, `r`, `d`, `q`, `t`) were read in the source and not run.
