"""Adversarial cases: a valid message broken in one known way, with an expected outcome.

Each case is a short, independent list of input lines. A runner gives each case
to a fresh parser, so one case cannot change the result of another.

Expected outcomes:

- `reject`: the input is invalid. A parser must not return a message.
- `recover`: a parser must still return the original message.
- `either`: the spec does not say. A parser can reject the input or return the
  original message, but it must not return a different message.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import zstandard

from ais_bench import __version__
from ais_bench.generator.bits import armor
from ais_bench.generator.encode import decode, encode, to_canonical
from ais_bench.generator.messages import SENDER_KIND, build_raw, choose_layout
from ais_bench.generator.nmea import Fragment, checksum, fragments
from ais_bench.generator.profile import Profile
from ais_bench.generator.rng import Rng
from ais_bench.generator.vessels import build_fleet

REJECT, RECOVER, EITHER = "reject", "recover", "either"
ARMOR_CHARS = "0123456789:;<=>?@ABCDEFGHIJKLMNOPQRSTUVWabcdefghijklmnopqrstuvw"
INVALID_ARMOR_CHARS = "XYZ[\\]^_~"
TALKERS = ("AB", "AD", "AN", "AR", "AS", "AT", "AX", "BS", "SA")
NOISE_LINES = (
    b"",
    b"   ",
    b"# comment",
    b"garbage line",
    b"!AIVDM",
    b"$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47",
)
HEX = "0123456789ABCDEF"
OVERSIZED_LINE_BYTES = (100_000, 300_000)
MULTIPART_TYPE = 5  # 424 bits, so two sentences.


@dataclass
class Case:
    mutation: str
    lines: list[bytes]
    expect: str
    golden: dict | None = None
    flagged_ok: bool = False  # A field may come back as None when the value is out of range.
    clean: list[str] | None = None  # The original message as valid lines. A runner decodes it as the baseline.


@dataclass
class Base:
    type_id: int
    layout: str
    bits: str
    golden: dict

    def clean(self) -> list[str]:
        return [part.render() for part in fragments(self.bits, sequence_id=0)]


class _Context:
    def __init__(self, profile: Profile, rng: Rng) -> None:
        self.profile = profile
        self.rng = rng
        self.fleet = build_fleet(profile, rng.spawn("fleet"))
        self.now_ms = profile.start_epoch_ms
        self._types = sorted(profile.type_mix)
        self._weights = [profile.type_mix[t] for t in self._types]

    def base(self, types: set[int] | None = None, fixed_length: bool = False, overrides: dict | None = None) -> Base:
        rng = self.rng
        while True:
            type_id = rng.weighted_choice(self._types, self._weights)
            if types is not None:
                type_id = rng.choice(sorted(types))
            layout = choose_layout(type_id, rng)
            if fixed_length and layout.has_tail:
                continue
            break
        vessel = rng.choice(self.fleet[SENDER_KIND[type_id]])
        raw = build_raw(layout, vessel, self.fleet, self.now_ms, rng)
        raw.update({k: v for k, v in (overrides or {}).items() if k in raw})
        bits = encode(type_id, layout.name, raw)
        _, _, decoded = decode(bits)
        golden = {"message_type": type_id, "layout": layout.name, **to_canonical(type_id, layout.name, decoded)}
        return Base(type_id, layout.name, bits, golden)

    def single(self, **kwargs) -> tuple[Base, Fragment]:
        """Return a message that fits in one sentence."""
        while True:
            base = self.base(**kwargs)
            parts = fragments(base.bits, channel=self.rng.choice("AB"), sequence_id=0)
            if len(parts) == 1:
                return base, parts[0]

    def multipart(self) -> tuple[Base, list[Fragment]]:
        base = self.base(types={MULTIPART_TYPE})
        parts = fragments(base.bits, channel=self.rng.choice("AB"), sequence_id=self.rng.randint(0, 9))
        assert len(parts) == 2
        return base, parts


def _bytes(*lines: str) -> list[bytes]:
    return [line.encode("latin-1") for line in lines]


def bad_checksum(ctx: _Context) -> Case:
    base, part = ctx.single()
    line = part.render()
    wrong = ctx.rng.choice([c for c in HEX if c != line[-1]])
    return Case("bad_checksum", _bytes(line[:-1] + wrong), REJECT)


def missing_checksum(ctx: _Context) -> Case:
    base, part = ctx.single()
    return Case("missing_checksum", _bytes(part.render().rsplit("*", 1)[0]), EITHER, base.golden, clean=base.clean())


def lowercase_checksum(ctx: _Context) -> Case:
    base, part = ctx.single()
    line = part.render()
    return Case("lowercase_checksum", _bytes(line[:-2] + line[-2:].lower()), EITHER, base.golden, clean=base.clean())


def truncated_sentence(ctx: _Context) -> Case:
    _, part = ctx.single()
    line = part.render()
    payload_end = line.rindex(",")  # Cut inside the payload. A cut after it only drops the checksum.
    return Case("truncated_sentence", _bytes(line[: ctx.rng.randint(8, payload_end - 1)]), REJECT)


def truncated_then_valid(ctx: _Context) -> Case:
    _, broken = ctx.single()
    base, part = ctx.single()
    line = broken.render()
    cut = line[: ctx.rng.randint(8, line.rindex(",") - 1)]
    return Case(
        "truncated_then_valid", [*_bytes(cut), *_bytes(part.render())], RECOVER, base.golden, clean=base.clean()
    )


def trailing_garbage(ctx: _Context) -> Case:
    base, part = ctx.single()
    suffix = ctx.rng.choice(("xyz", " ", ",,,", "\x00"))
    return Case("trailing_garbage", _bytes(part.render() + suffix), EITHER, base.golden, clean=base.clean())


def leading_garbage(ctx: _Context) -> Case:
    base, part = ctx.single()
    return Case("leading_garbage", _bytes("junk" + part.render()), EITHER, base.golden, clean=base.clean())


def tag_block_bad_checksum(ctx: _Context) -> Case:
    base, part = ctx.single()
    body = f"c:{ctx.now_ms // 1000},s:RX1"
    wrong = ctx.rng.choice([c for c in HEX if c != checksum(body)[-1]])
    return Case(
        "tag_block_bad_checksum",
        _bytes(f"\\{body}*{checksum(body)[0]}{wrong}\\{part.render()}"),
        EITHER,
        base.golden,
        clean=base.clean(),
    )


def truncated_payload(ctx: _Context) -> Case:
    _, part = ctx.single(fixed_length=True)
    cut = ctx.rng.randint(3, min(12, len(part.payload) - 2))
    shorter = Fragment(1, 1, "", part.channel, part.payload[:-cut], 0)
    return Case("truncated_payload", _bytes(shorter.render()), REJECT)


def extended_payload(ctx: _Context) -> Case:
    base, _ = ctx.single(fixed_length=True)
    extra = "".join(ctx.rng.choice("01") for _ in range(ctx.rng.randint(8, 60)))
    payload, pad = armor(base.bits + extra)
    if len(payload) > 60:
        payload, pad = payload[:60], 0
    return Case(
        "extended_payload",
        _bytes(Fragment(1, 1, "", "A", payload, pad).render()),
        EITHER,
        base.golden,
        clean=base.clean(),
    )


def invalid_fill_bits(ctx: _Context) -> Case:
    _, part = ctx.single()
    broken = Fragment(1, 1, "", part.channel, part.payload, ctx.rng.choice((6, 7, 8, 9)))
    return Case("invalid_fill_bits", _bytes(broken.render()), REJECT)


def invalid_armor_char(ctx: _Context) -> Case:
    _, part = ctx.single()
    index = ctx.rng.randrange(len(part.payload))
    payload = part.payload[:index] + ctx.rng.choice(INVALID_ARMOR_CHARS) + part.payload[index + 1 :]
    return Case("invalid_armor_char", _bytes(Fragment(1, 1, "", part.channel, payload, part.pad).render()), REJECT)


def empty_payload(ctx: _Context) -> Case:
    return Case("empty_payload", _bytes(Fragment(1, 1, "", "A", "", 0).render()), REJECT)


def orphan_first_fragment(ctx: _Context) -> Case:
    _, parts = ctx.multipart()
    return Case("orphan_first_fragment", _bytes(parts[0].render()), REJECT)


def orphan_last_fragment(ctx: _Context) -> Case:
    _, parts = ctx.multipart()
    return Case("orphan_last_fragment", _bytes(parts[1].render()), REJECT)


def out_of_order_fragments(ctx: _Context) -> Case:
    base, parts = ctx.multipart()
    return Case(
        "out_of_order_fragments", _bytes(parts[1].render(), parts[0].render()), EITHER, base.golden, clean=base.clean()
    )


def duplicate_fragment(ctx: _Context) -> Case:
    base, parts = ctx.multipart()
    return Case(
        "duplicate_fragment",
        _bytes(parts[0].render(), parts[0].render(), parts[1].render()),
        EITHER,
        base.golden,
        clean=base.clean(),
    )


def mismatched_sequence_id(ctx: _Context) -> Case:
    _, parts = ctx.multipart()
    other = Fragment(2, 2, str((int(parts[0].sequence) + 1) % 10), parts[1].channel, parts[1].payload, parts[1].pad)
    return Case("mismatched_sequence_id", _bytes(parts[0].render(), other.render()), REJECT)


def mismatched_total(ctx: _Context) -> Case:
    _, parts = ctx.multipart()
    other = Fragment(3, 2, parts[1].sequence, parts[1].channel, parts[1].payload, parts[1].pad)
    return Case("mismatched_total", _bytes(parts[0].render(), other.render()), REJECT)


def inconsistent_channel(ctx: _Context) -> Case:
    base, parts = ctx.multipart()
    other = Fragment(2, 2, parts[1].sequence, "B" if parts[0].channel == "A" else "A", parts[1].payload, parts[1].pad)
    return Case(
        "inconsistent_channel", _bytes(parts[0].render(), other.render()), EITHER, base.golden, clean=base.clean()
    )


def noise_lines(ctx: _Context) -> Case:
    base, part = ctx.single()
    rng = ctx.rng
    before = [rng.choice(NOISE_LINES) for _ in range(rng.randint(0, 2))]
    after = [rng.choice(NOISE_LINES) for _ in range(rng.randint(0, 2))]
    return Case("noise_lines", [*before, *_bytes(part.render()), *after], RECOVER, base.golden, clean=base.clean())


def non_ascii_bytes(ctx: _Context) -> Case:
    rng = ctx.rng
    junk = bytes(rng.randint(0x80, 0xFF) for _ in range(rng.randint(20, 120)))
    return Case("non_ascii_bytes", [b"!AIVDM,1,1,,A," + junk], REJECT)


def nul_bytes(ctx: _Context) -> Case:
    _, part = ctx.single()
    index = ctx.rng.randrange(1, max(2, len(part.payload)))
    payload = part.payload[:index] + "\x00" + part.payload[index + 1 :]
    return Case("nul_bytes", _bytes(Fragment(1, 1, "", part.channel, payload, part.pad).render()), REJECT)


def oversized_line_then_valid(ctx: _Context) -> Case:
    base, part = ctx.single()
    size = ctx.rng.randint(*OVERSIZED_LINE_BYTES)
    return Case(
        "oversized_line_then_valid",
        [b"!AIVDM,1,1,,A," + b"A" * size, *_bytes(part.render())],
        RECOVER,
        base.golden,
        clean=base.clean(),
    )


def other_talker(ctx: _Context) -> Case:
    base, part = ctx.single()
    talker = ctx.rng.choice(TALKERS)
    vdm = ctx.rng.choice(("VDM", "VDO"))
    return Case("other_talker", _bytes(part.render(talker, vdm)), RECOVER, base.golden, clean=base.clean())


OUT_OF_RANGE = (
    (1, lambda rng: {"lon": 200 * 600000}),
    (1, lambda rng: {"lat": 95 * 600000}),
    (1, lambda rng: {"sog": 1022}),
    (1, lambda rng: {"cog": 3599}),
    (1, lambda rng: {"nav_status": rng.randint(9, 14)}),
    (1, lambda rng: {"mmsi": 0}),
    (1, lambda rng: {"mmsi": (1 << 30) - 1}),
    (1, lambda rng: {"timestamp": rng.randint(61, 63)}),
    (1, lambda rng: {"true_heading": rng.randint(360, 510)}),
    (5, lambda rng: {"eta_month": 13}),
    (5, lambda rng: {"eta_hour": 25}),
    (5, lambda rng: {"eta_day": 31}),
    (5, lambda rng: {"epfd": rng.randint(9, 15)}),
    (5, lambda rng: {"ship_type": rng.randint(100, 255)}),
    (5, lambda rng: {"draught": 255}),
)


def out_of_range_values(ctx: _Context) -> Case:
    type_id, make = ctx.rng.choice(OUT_OF_RANGE)
    base = ctx.base(types={type_id}, overrides=make(ctx.rng))
    lines = [f.render() for f in fragments(base.bits, sequence_id=ctx.rng.randint(0, 9))]
    return Case("out_of_range_values", _bytes(*lines), EITHER, base.golden, flagged_ok=True)


def fuzz_payload(ctx: _Context) -> Case:
    rng = ctx.rng
    payload = "".join(rng.choice(ARMOR_CHARS) for _ in range(rng.randint(1, 60)))
    return Case(
        "fuzz_payload", _bytes(Fragment(1, 1, "", rng.choice("AB"), payload, rng.randint(0, 5)).render()), EITHER
    )


def fuzz_bytes(ctx: _Context) -> Case:
    rng = ctx.rng
    _, part = ctx.single()
    line = bytearray(part.render().encode("latin-1"))
    for _ in range(rng.randint(1, 4)):
        line[rng.randrange(len(line))] = rng.randint(0x20, 0x7E)
    return Case("fuzz_bytes", [bytes(line)], EITHER)


MUTATIONS: dict[str, Callable[[_Context], Case]] = {
    fn.__name__: fn
    for fn in (
        bad_checksum,
        missing_checksum,
        lowercase_checksum,
        truncated_sentence,
        truncated_then_valid,
        trailing_garbage,
        leading_garbage,
        tag_block_bad_checksum,
        truncated_payload,
        extended_payload,
        invalid_fill_bits,
        invalid_armor_char,
        empty_payload,
        orphan_first_fragment,
        orphan_last_fragment,
        out_of_order_fragments,
        duplicate_fragment,
        mismatched_sequence_id,
        mismatched_total,
        inconsistent_channel,
        noise_lines,
        non_ascii_bytes,
        nul_bytes,
        oversized_line_then_valid,
        other_talker,
        out_of_range_values,
        fuzz_payload,
        fuzz_bytes,
    )
}


def make_cases(profile: Profile, seed: int, per_mutation: int) -> list[Case]:
    """Make `per_mutation` cases of each mutation. Each mutation draws from its own random stream."""
    root = Rng(seed)
    cases = []
    for name, mutation in MUTATIONS.items():
        ctx = _Context(profile, root.spawn(name))
        cases.extend(mutation(ctx) for _ in range(per_mutation))
    return cases


@dataclass
class _Writer:
    path: Path
    _file: object = field(init=False)
    _stream: object = field(init=False)
    _hash: object = field(init=False, default_factory=hashlib.sha256)

    def __post_init__(self) -> None:
        self._file = self.path.open("wb")
        self._stream = zstandard.ZstdCompressor(level=9).stream_writer(self._file)

    def write(self, data: bytes) -> None:
        self._hash.update(data)
        self._stream.write(data)

    def close(self) -> str:
        self._stream.close()
        self._file.close()
        return self._hash.hexdigest()


def write_dataset(
    cases: list[Case], out_dir: Path, dataset_id: str, seed: int, profile: Profile, profile_sha256: str
) -> dict:
    """Write `<id>.nmea.zst`, `<id>.cases.jsonl.zst`, and `<id>.json`."""
    out_dir.mkdir(parents=True, exist_ok=True)
    data = _Writer(out_dir / f"{dataset_id}.nmea.zst")
    case_file = _Writer(out_dir / f"{dataset_id}.cases.jsonl.zst")
    line_number = 0
    now_ms = profile.start_epoch_ms
    for index, case in enumerate(cases):
        for line in case.lines:
            if b"\n" in line:
                raise ValueError(f"case {index} ({case.mutation}) has a newline inside a line")
            data.write(f"{now_ms}\t".encode("ascii") + line + b"\n")
            now_ms += 1
        record = {
            "case": index,
            "mutation": case.mutation,
            "first_line": line_number + 1,
            "lines": len(case.lines),
            "expect": case.expect,
            "flagged_ok": case.flagged_ok,
            "golden": case.golden,
            "clean_lines": case.clean,
        }
        line_number += len(case.lines)
        case_file.write((json.dumps(record, separators=(",", ":")) + "\n").encode("ascii"))
    counts: dict[str, int] = {}
    for case in cases:
        counts[case.mutation] = counts.get(case.mutation, 0) + 1
    sidecar = {
        "id": dataset_id,
        "visibility": "synthetic",
        "kind": "adversarial",
        "license": "CC0-1.0",
        "source": "Generated by ais-bench: valid messages broken in one known way.",
        "lines": line_number,
        "cases": len(cases),
        "sha256": data.close(),
        "cases_sha256": case_file.close(),
        "generator": {"version": __version__, "seed": seed, "profile": profile.label, "profile_sha256": profile_sha256},
        "mutation_counts": counts,
    }
    (out_dir / f"{dataset_id}.json").write_text(json.dumps(sidecar, indent=2) + "\n")
    return sidecar
