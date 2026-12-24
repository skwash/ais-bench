"""Consensus reference for datasets that have no golden file.

The reference comes from a vote of independent decoder families, not from the truth. See "Consensus reference" in
`docs/design.md`. In short:

- The neutral reader of `ais_bench.score.completeness` names the messages and their types. A message is a line
  that holds the last fragment of a valid message.
- A family decodes a message when a run of the family returns a record at that line, without an error, with the
  type of the reader. A family votes on a field only when its record holds the field.
- The vote needs `MIN_FAMILIES` families and allows `MAX_DISSENT` dissenting families. The tier of a field value is
  `unanimous`, `majority`, `split`, or `insufficient`. Only the first two tiers enter the consensus golden file.
- A run is scored against the vote of the other families (leave one family out), so it never scores against a
  reference that it helped to make.

The module reads the records of the runs in one streaming pass in line order. It holds one message at a time.
It writes the consensus golden file (values, local only) and aggregate counts (no values, no lines).
"""

from __future__ import annotations

import heapq
import io
import json
import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

import zstandard

from ais_bench.describe import MIN_PUBLIC_COUNT
from ais_bench.generator.schema import Field, Kind
from ais_bench.score.accuracy import (
    ANY_LAYOUT,
    META_KEYS,
    NOT_SCORED,
    Tally,
    _compare,
    _line_outcome,
    _numeric_match,
    compare_fields,
    field_table,
)
from ais_bench.score.completeness import BAD_CHECKSUM, LINE_KEY, NOT_REFERENCE, _open

SCHEMA_VERSION = 1
MIN_FAMILIES = 3  # Families that must agree on a field value. A family counts once, however many runs it has.
MAX_DISSENT = 1  # Families that may disagree with the agreeing families.
# A run belongs to the family whose prefix starts its name. All runs of a family decode with the same code, so the
# family votes once. A run that matches no prefix is a family of its own. `--family RUN=FAMILY` overrides this.
DECODER_FAMILIES = (
    ("libais", "libais"),  # The Python binding and the compiled harness use one C++ decoder.
    ("marlin", "marlin"),  # The Python binding and the compiled harness use one Rust decoder.
    ("pyais", "pyais"),
    ("aisparser", "aisparser"),  # All variants use one decoder.
    ("ais-nmea-decoder", "ais-nmea-decoder"),
    ("nmea_plus", "nmea_plus"),
)
UNANIMOUS, MAJORITY, SPLIT, INSUFFICIENT = "unanimous", "majority", "split", "insufficient"
TIERS = (UNANIMOUS, MAJORITY, SPLIT, INSUFFICIENT)
GOLDEN_TIERS = (UNANIMOUS, MAJORITY)
OPEN_VISIBILITIES = ("public", "synthetic")  # Any other dataset keeps its values local and publishes counts only.
OUTCOMES = ("correct", "sentinel", "wrong", "absent")
ABSTAIN = object()  # A family whose runs disagree with each other casts no vote on the field.


@dataclass(frozen=True, slots=True)
class Rules:
    min_families: int = MIN_FAMILIES
    max_dissent: int = MAX_DISSENT


@dataclass(frozen=True, slots=True)
class Verdict:
    tier: str
    value: object
    agree: tuple[str, ...]
    dissent: tuple[str, ...]


def family_of(run: str, overrides: dict[str, str] | None = None) -> str:
    if overrides and run in overrides:
        return overrides[run]
    for prefix, family in DECODER_FAMILIES:
        if run == prefix or run.startswith(prefix + "-"):
            return family
    return run


_FIELD_CACHE: dict[int, dict[str, Field]] = {}


def scored_fields(type_id: int) -> dict[str, Field]:
    """Return the fields of a message type that the scorer compares, by name."""
    if type_id not in _FIELD_CACHE:
        _FIELD_CACHE[type_id] = {
            name: field
            for name, field in field_table(type_id, ANY_LAYOUT).items()
            if name not in META_KEYS
            and name not in NOT_SCORED
            and field.kind is not Kind.RAW
            and not name.startswith("spare")
        }
    return _FIELD_CACHE[type_id]


def normalize(value, field: Field):
    """Put a value in the form that the vote compares.

    Text loses its padding, booleans become booleans, and the raw not-available code becomes None. A library that
    returns the raw code and a library that returns None both say "not available", so they agree. The score still
    separates them: the scorer reports the raw code against None as `sentinel`.
    """
    if field.kind is Kind.TEXT:
        return "" if value is None else value.rstrip("@ ") if isinstance(value, str) else value
    if field.kind is Kind.BOOL and isinstance(value, (bool, int)):
        return bool(value)
    if field.not_available is not None and _numeric_match(value, field.not_available / field.scale, field):
        return None
    return value


def agree(left, right, field: Field) -> bool:
    """Two normalized values agree when the scorer would call one correct against the other."""
    if isinstance(left, float) and math.isnan(left):
        return False
    return left == right and type(left) is type(right) or _compare(left, right, field) == "correct"


def _all_identical(values: Iterable, first) -> bool:
    kind = type(first)
    return first == first and all(v == first and type(v) is kind for v in values)  # noqa: PLR0124 (NaN never agrees)


def _clusters(items: Iterable[tuple[str, object]], field: Field) -> list[tuple[object, list[str]]]:
    clusters: list[tuple[object, list[str]]] = []
    for name, value in sorted(items, key=lambda item: item[0]):
        for representative, members in clusters:
            if agree(representative, value, field):
                members.append(name)
                break
        else:
            clusters.append((value, [name]))
    return clusters


def vote(values: dict[str, object], field: Field, rules: Rules = Rules(), exclude: str | None = None) -> Verdict:
    """Return the verdict on one field. `values` maps each voting family to its normalized value."""
    voters = {family: value for family, value in values.items() if family != exclude}
    if len(voters) < rules.min_families:
        return Verdict(INSUFFICIENT, None, (), tuple(sorted(voters)))
    first = next(iter(voters.values()))
    if _all_identical(voters.values(), first):
        return Verdict(UNANIMOUS, first, tuple(sorted(voters)), ())
    clusters = _clusters(voters.items(), field)
    representative, top = max(clusters, key=lambda cluster: len(cluster[1]))
    dissent = tuple(sorted(family for family in voters if family not in top))
    if len(top) < rules.min_families or len(dissent) > rules.max_dissent or len(top) <= len(dissent):
        return Verdict(SPLIT, None, (), tuple(sorted(voters)))
    return Verdict(UNANIMOUS if not dissent else MAJORITY, representative, tuple(sorted(top)), dissent)


def family_value(values: list, field: Field):
    """Return the value that the runs of one family report, or ABSTAIN when no value has a strict plurality."""
    if len(values) == 1 or _all_identical(values, values[0]):
        return values[0]
    clusters = _clusters(((str(i), v) for i, v in enumerate(values)), field)
    sizes = sorted((len(members) for _, members in clusters), reverse=True)
    if len(sizes) > 1 and sizes[0] == sizes[1]:
        return ABSTAIN
    return max(clusters, key=lambda cluster: len(cluster[1]))[0]


def collect_values(type_id: int, decoded: dict[str, list[dict]]) -> tuple[dict[str, dict[str, object]], Counter]:
    """Return the vote table (field, then family) and the count of fields where a family disagrees with itself."""
    table = scored_fields(type_id)
    values: dict[str, dict[str, object]] = {}
    inner = Counter()
    for family, records in decoded.items():
        for name in {key for record in records for key in record if key in table}:
            field = table[name]
            value = family_value([normalize(r[name], field) for r in records if name in r], field)
            if value is ABSTAIN:
                inner[(family, name)] += 1
            else:
                values.setdefault(name, {})[family] = value
    return values, inner


def verdicts(type_id: int, values: dict[str, dict[str, object]], rules: Rules, exclude: str | None = None):
    table = scored_fields(type_id)
    return {name: vote(by_family, table[name], rules, exclude) for name, by_family in values.items()}


def golden_record(line: int, type_id: int, verdict_by_field: dict[str, Verdict]) -> dict | None:
    """Return the golden message of the fields with at least majority confidence, or None when there are none."""
    fields = {name: v for name, v in verdict_by_field.items() if v.tier in GOLDEN_TIERS}
    if not fields:
        return None
    record = {"line": line, "layout": ANY_LAYOUT, "message_type": type_id}
    record.update({name: fields[name].value for name in sorted(fields)})
    majority = sorted(name for name, v in fields.items() if v.tier == MAJORITY)
    record["confidence"] = MAJORITY if majority else UNANIMOUS
    if majority:
        record["majority"] = majority
    return record


def _line_number(raw: bytes) -> int:
    end = raw.index(b",", 8) if b"," in raw[8:] else raw.index(b"}", 8)
    return int(raw[8:end])


def iter_run_lines(path: Path) -> Iterator[tuple[int, bytes]]:
    """Yield (line, raw record) for the first record of each line of a records file. Lines must not decrease."""
    previous = 0
    with _open(path) as stream:
        for raw in stream:
            if not raw.startswith(LINE_KEY):
                continue
            line = _line_number(raw)
            if line == previous:
                continue
            if line < previous:
                raise ValueError(f"{path}: line {line} follows line {previous}. Sort the records by line.")
            previous = line
            yield line, raw


def merge_runs(streams: dict[str, Iterator[tuple[int, bytes]]]) -> Iterator[tuple[int, dict[str, bytes]]]:
    """Yield (line, raw record of each run that has the line) in line order, one line at a time."""
    heap: list[tuple[int, str, bytes]] = []
    for run, stream in streams.items():
        first = next(stream, None)
        if first:
            heap.append((first[0], run, first[1]))
    heapq.heapify(heap)
    while heap:
        line = heap[0][0]
        group: dict[str, bytes] = {}
        while heap and heap[0][0] == line:
            _, run, raw = heapq.heappop(heap)
            group[run] = raw
            following = next(streams[run], None)
            if following:
                heapq.heappush(heap, (following[0], run, following[1]))
        yield line, group


class Aggregate:
    """Counts of the vote. It holds no value and no line."""

    def __init__(self) -> None:
        self.messages = Counter()  # by type: in_consensus, no_consensus
        self.tiers = defaultdict(lambda: defaultdict(Counter))  # type, field, tier
        self.dissent = defaultdict(lambda: defaultdict(Counter))  # family, type, field
        self.inner = defaultdict(Counter)  # family, field: runs of one family disagree
        self.decoded = defaultdict(Counter)  # family, type
        self.wrong_type = defaultdict(Counter)  # family, type

    def add(self, type_id: int, verdict_by_field: dict[str, Verdict], in_consensus: bool) -> None:
        self.messages[(type_id, "in_consensus" if in_consensus else "no_consensus")] += 1
        for name, verdict in verdict_by_field.items():
            self.tiers[type_id][name][verdict.tier] += 1
            if verdict.tier in GOLDEN_TIERS:
                for family in verdict.dissent:
                    self.dissent[family][type_id][name] += 1

    def report(self, reference: Counter) -> dict:
        types = {}
        for type_id in sorted(reference):
            fields = {n: {t: c.get(t, 0) for t in TIERS} for n, c in sorted(self.tiers.get(type_id, {}).items())}
            types[str(type_id)] = {
                "reference": reference[type_id],
                "in_consensus": self.messages[(type_id, "in_consensus")],
                "no_consensus": self.messages[(type_id, "no_consensus")],
                "fields": fields,
            }
        tier_totals = Counter()
        for fields in self.tiers.values():
            for counts in fields.values():
                tier_totals.update(counts)
        return {
            "messages": {
                "reference": sum(reference.values()),
                "in_consensus": sum(v for (_, kind), v in self.messages.items() if kind == "in_consensus"),
                "no_consensus": sum(v for (_, kind), v in self.messages.items() if kind == "no_consensus"),
            },
            "field_values": {tier: tier_totals.get(tier, 0) for tier in TIERS},
            "types": types,
            "dissent": {
                family: {str(t): dict(sorted(c.items())) for t, c in sorted(by_type.items())}
                for family, by_type in sorted(self.dissent.items())
            },
            "family_self_disagreement": {family: dict(sorted(c.items())) for family, c in sorted(self.inner.items())},
            "family_decoded": {family: {str(t): n for t, n in sorted(c.items())} for family, c in self.decoded.items()},
            "family_wrong_type": {
                family: {str(t): n for t, n in sorted(c.items())} for family, c in self.wrong_type.items()
            },
        }


class _RunScore:
    """The score of one run against the reference without its family."""

    def __init__(self) -> None:
        self.by_tier = {tier: Counter() for tier in GOLDEN_TIERS}
        self.tally = Tally(on_field=self._count, examples=False, track_lines=False)

    def _count(self, expected: dict, name: str, outcome: str) -> None:
        tier = MAJORITY if name in expected.get("majority", ()) else UNANIMOUS
        self.by_tier[tier][outcome] += 1

    def report(self) -> dict:
        full = self.tally.report(0)
        for stats in full["types"].values():
            stats.pop("examples", None)
            stats.pop("error_examples", None)
        return {
            "types": full["types"],
            "totals": full["totals"],
            "by_tier": {tier: {o: c.get(o, 0) for o in OUTCOMES} for tier, c in self.by_tier.items()},
        }


def run_consensus(
    reference: bytearray,
    streams: dict[str, Iterator[tuple[int, bytes]]],
    families: dict[str, str],
    golden_out: Path | None = None,
    rules: Rules = Rules(),
) -> tuple[dict, dict[str, dict]]:
    """Return (aggregate, per-run scores). Write the consensus golden file to `golden_out` when it is given.

    `streams` maps a run name to its records in line order, and `families` maps a run name to its family.
    """
    runs = sorted(streams)
    scores = {run: _RunScore() for run in runs}
    aggregate = Aggregate()
    reference_counts = Counter(kind for kind in reference if kind < BAD_CHECKSUM)
    with GoldenWriter(golden_out) as writer:
        for line, group in merge_runs(streams):
            type_id = reference[line] if line < len(reference) else NOT_REFERENCE
            if type_id >= BAD_CHECKSUM:
                continue
            records = {run: json.loads(raw) for run, raw in group.items()}
            decoded: dict[str, list[dict]] = defaultdict(list)
            for run in runs:
                record = records.get(run)
                if record is None:
                    continue
                outcome = _line_outcome(record, type_id)
                family = families[run]
                if outcome == "decoded":
                    if family not in decoded:
                        aggregate.decoded[family][type_id] += 1
                    decoded[family].append(record)
                elif outcome == "wrong_type":
                    aggregate.wrong_type[family][type_id] += 1
            values, inner = collect_values(type_id, decoded)
            for (family, name), count in inner.items():
                aggregate.inner[family][name] += count
            full = verdicts(type_id, values, rules)
            golden = golden_record(line, type_id, full)
            aggregate.add(type_id, full, golden is not None)
            if golden is not None and writer is not None:
                writer.write(json.dumps(golden, separators=(",", ":")).encode("ascii") + b"\n")
            without: dict[str, dict | None] = {}
            for run in runs:
                family = families[run]
                if family not in without:
                    without[family] = _golden_without(line, type_id, values, full, family, rules, golden)
                if without[family] is not None:
                    scores[run].tally.add(without[family], records.get(run))
    return aggregate.report(reference_counts), {run: scores[run].report() for run in runs}


def _golden_without(line, type_id, values, full, family, rules, golden) -> dict | None:
    """Return the golden message that the families other than `family` vote for."""
    if not any(family in by_family for by_family in values.values()):
        return golden
    table = scored_fields(type_id)
    changed = {}
    for name, by_family in values.items():
        verdict = full[name]
        if family not in by_family:
            changed[name] = verdict
        elif verdict.tier == UNANIMOUS:
            # Every voter agrees, so the others still agree when at least `min_families` of them remain.
            enough = len(by_family) - 1 >= rules.min_families
            changed[name] = Verdict(UNANIMOUS, verdict.value, (), ()) if enough else Verdict(INSUFFICIENT, None, (), ())
        else:
            changed[name] = vote(by_family, table[name], rules, exclude=family)
    return golden_record(line, type_id, changed)


class GoldenWriter:
    """Write lines to a zstd file, or ignore them when there is no path."""

    def __init__(self, path: Path | None) -> None:
        self.path = path
        self._handle: io.BufferedWriter | None = None
        self._writer = None

    def __enter__(self):
        if self.path is None:
            return None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._handle = self.path.open("wb")
        self._writer = zstandard.ZstdCompressor(level=9).stream_writer(self._handle)
        return self._writer

    def __exit__(self, *exc) -> None:
        if self._writer is not None:
            self._writer.close()
            self._handle.close()


def iter_golden(path: Path) -> Iterator[dict]:
    """Stream a golden file (`.jsonl.zst`) one message at a time."""
    with _open(path) as stream:
        for raw in stream:
            yield json.loads(raw)


def validate_against_golden(consensus: Iterable[dict], truth: Iterable[dict], examples: int = 3) -> dict:
    """Compare a consensus golden file with the true golden file of a synthetic dataset. Both are in line order.

    Each field of the true message gets one outcome. `absent` means the consensus does not hold the field, because
    it had no quorum. The agreement rate counts only the fields that the consensus holds.
    """
    by_field: dict[tuple[int, str], Counter] = defaultdict(Counter)
    by_tier = {tier: Counter() for tier in GOLDEN_TIERS}
    wrong_examples: dict[tuple[int, str], list] = defaultdict(list)
    counts = Counter()
    truth_iter, consensus_iter = iter(truth), iter(consensus)
    true_message, message = next(truth_iter, None), next(consensus_iter, None)
    while true_message is not None or message is not None:
        if message is None or (true_message is not None and true_message["line"] < message["line"]):
            counts["truth_only"] += 1
            true_message = next(truth_iter, None)
        elif true_message is None or message["line"] < true_message["line"]:
            counts["consensus_only"] += 1
            message = next(consensus_iter, None)
        else:
            counts["both"] += 1
            if message["message_type"] != true_message["message_type"]:
                counts["type_mismatch"] += 1
            else:
                _compare_messages(true_message, message, by_field, by_tier, wrong_examples, examples)
            true_message, message = next(truth_iter, None), next(consensus_iter, None)
    totals = Counter()
    for outcomes in by_field.values():
        totals.update(outcomes)
    held = totals["correct"] + totals["wrong"] + totals["sentinel"]
    disagree = sorted(
        (
            {
                "message_type": type_id,
                "field": name,
                "compared": sum(c.values()) - c["absent"],
                "wrong": c["wrong"] + c["sentinel"],
                "examples": wrong_examples.get((type_id, name), []),
            }
            for (type_id, name), c in by_field.items()
            if c["wrong"] or c["sentinel"]
        ),
        key=lambda entry: (-entry["wrong"], entry["message_type"], entry["field"]),
    )
    return {
        "messages": {
            "truth": counts["both"] + counts["truth_only"],
            "consensus": counts["both"] + counts["consensus_only"],
            "both": counts["both"],
            "truth_only": counts["truth_only"],
            "consensus_only": counts["consensus_only"],
            "type_mismatch": counts["type_mismatch"],
        },
        "fields": {
            "true_fields": held + totals["absent"],
            "in_consensus": held,
            "correct": totals["correct"],
            "wrong": totals["wrong"],
            "sentinel": totals["sentinel"],
            "agreement": round(totals["correct"] / held, 6) if held else 0.0,
            "coverage": round(held / (held + totals["absent"]), 6) if held + totals["absent"] else 0.0,
        },
        "by_tier": {
            tier: {
                **{o: c.get(o, 0) for o in OUTCOMES if o != "absent"},
                "agreement": round(c["correct"] / sum(c.values()), 6) if sum(c.values()) else None,
            }
            for tier, c in by_tier.items()
        },
        "wrong_fields": disagree,
    }


def _compare_messages(truth: dict, message: dict, by_field, by_tier, wrong_examples, examples: int) -> None:
    for name, outcome in compare_fields(truth, message).items():
        by_field[(truth["message_type"], name)][outcome] += 1
        if outcome != "absent":
            tier = MAJORITY if name in message.get("majority", ()) else UNANIMOUS
            by_tier[tier][outcome] += 1
        if outcome in ("wrong", "sentinel") and len(wrong_examples[(truth["message_type"], name)]) < examples:
            wrong_examples[(truth["message_type"], name)].append(
                {"line": truth["line"], "true": truth[name], "consensus": message[name]}
            )


def suppress_small(node, minimum: int = MIN_PUBLIC_COUNT):
    """Replace each count below `minimum` with None, as the describe report does for a private dataset."""
    if isinstance(node, dict):
        return {key: suppress_small(value, minimum) for key, value in node.items()}
    if isinstance(node, int) and not isinstance(node, bool) and 0 < node < minimum:
        return None
    return node


def check_no_values(report: dict, allowed_words: set[str]) -> list[str]:
    """Return the problems in an aggregate: a text value that is not a known name, or a key that is not a name."""
    problems = []

    def word_ok(word: str) -> bool:
        return word in allowed_words or word.isidentifier() or word.isdigit()

    def walk(node, path: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if not word_ok(str(key)):
                    problems.append(f"{path}: the key {str(key)!r} is not a name")
                walk(value, f"{path}.{key}")
        elif isinstance(node, list):
            for value in node:
                walk(value, path)
        elif isinstance(node, str) and node not in allowed_words:
            problems.append(f"{path}: the text {node!r} is not a known name")
        elif isinstance(node, float) and not (0.0 <= node <= 1.0):
            problems.append(f"{path}: the float {node!r} is not a share")

    walk(report, "$")
    return problems


def open_runs(paths: dict[str, Path]) -> dict[str, Iterator[tuple[int, bytes]]]:
    return {run: iter_run_lines(path) for run, path in paths.items()}


def build_reports(
    prefix: Path,
    paths: dict[str, Path],
    overrides: dict[str, str],
    golden_out: Path | None,
    cache_dir: Path | None = None,
    truth: Path | None = None,
    rules: Rules = Rules(),
) -> tuple[dict, dict[str, dict]]:
    """Run the vote on a dataset and return (aggregate result, per-run results). Both hold counts only."""
    from ais_bench.dataset_io import read_sidecar
    from ais_bench.score.completeness import REFERENCE_VERSION, load_reference

    sidecar = read_sidecar(prefix)
    cache = (
        cache_dir / f"{sidecar['id']}.{sidecar['sha256'][:12]}.{REFERENCE_VERSION}.reference.zst" if cache_dir else None
    )
    reference = load_reference(prefix, sidecar["lines"], cache)
    families = {run: family_of(run, overrides) for run in paths}
    aggregate, per_run = run_consensus(reference, open_runs(paths), families, golden_out, rules)
    members: dict[str, list[str]] = defaultdict(list)
    for run, family in sorted(families.items()):
        members[family].append(run)
    method = {
        "min_families": rules.min_families,
        "max_dissent": rules.max_dissent,
        "families": dict(sorted(members.items())),
    }
    visibility = sidecar.get("visibility", "public")
    result = {
        "schema": SCHEMA_VERSION,
        "dataset": sidecar["id"],
        "visibility": visibility,
        "method": method,
        **aggregate,
    }
    if truth is not None and golden_out is not None:
        result["validation"] = validate_against_golden(iter_golden(golden_out), iter_golden(truth))
    run_results = {
        run: {
            "schema": SCHEMA_VERSION,
            "run": run,
            "family": families[run],
            "dataset": sidecar["id"],
            "visibility": visibility,
            "min_families": rules.min_families,
            "max_dissent": rules.max_dissent,
            **report,
        }
        for run, report in per_run.items()
    }
    if visibility not in OPEN_VISIBILITIES:
        result = suppress_small(result)
        run_results = {run: suppress_small(report) for run, report in run_results.items()}
    return result, run_results


def allowed_words(report: dict) -> set[str]:
    """The names that a result may hold as text: the dataset, the run, the families, and the fixed labels."""
    words = {report["dataset"], report["visibility"], *TIERS, *OUTCOMES, *OPEN_VISIBILITIES, "private"}
    words.update(report[key] for key in ("run", "family") if key in report)
    for family, runs in report.get("method", {}).get("families", {}).items():
        words.add(family)
        words.update(runs)
    return words


def attach_true_accuracy(run_results: dict[str, dict], results_dir: Path) -> None:
    """Add the field totals of the true accuracy result of each run, so a reader can compare the two scores."""
    for run, report in run_results.items():
        path = results_dir / f"{run}.accuracy.json"
        if path.exists():
            totals = json.loads(path.read_text())["totals"]
            report["true_accuracy"] = {k: totals.get(f"field_{k}", 0) for k in OUTCOMES}


def write_reports(result: dict, run_results: dict[str, dict], results_dir: Path) -> list[Path]:
    """Write `<dataset>.consensus.json` and `<run>.consensus-accuracy.<dataset>.json`. Refuse a private leak."""
    if result["visibility"] not in OPEN_VISIBILITIES:
        problems = check_no_values(result, allowed_words(result))
        for report in run_results.values():
            problems += check_no_values(report, allowed_words(report))
        if problems:
            raise ValueError("an aggregate of a private dataset holds more than counts: " + "; ".join(problems[:5]))
    results_dir.mkdir(parents=True, exist_ok=True)
    written = [results_dir / f"{result['dataset']}.consensus.json"]
    written[0].write_text(json.dumps(result, indent=2) + "\n")
    for run, report in run_results.items():
        path = results_dir / f"{run}.consensus-accuracy.{result['dataset']}.json"
        path.write_text(json.dumps(report, indent=2) + "\n")
        written.append(path)
    return written
