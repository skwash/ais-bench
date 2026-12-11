import json
from pathlib import Path

import pytest
import zstandard

from ais_bench import __version__
from ais_bench.generator.bits import dearmor
from ais_bench.generator.dataset import generate
from ais_bench.generator.encode import decode, to_canonical
from ais_bench.generator.nmea import checksum
from ais_bench.generator.profile import load_profile

PROFILE = Path(__file__).parent.parent / "profiles" / "realistic-v1.toml"


def read_lines(path: Path) -> list[str]:
    with path.open("rb") as stream:
        return zstandard.ZstdDecompressor().stream_reader(stream).read().decode("ascii").splitlines()


@pytest.fixture(scope="module")
def dataset(tmp_path_factory):
    out = tmp_path_factory.mktemp("dataset")
    sidecar = generate(
        load_profile(PROFILE), seed=7, message_count=6000, out_dir=out, dataset_id="t", profile_sha256="x"
    )
    return out, sidecar


def test_same_seed_gives_same_bytes(tmp_path):
    profile = load_profile(PROFILE)
    first = generate(profile, 3, 500, tmp_path / "a", "t", "x")
    second = generate(profile, 3, 500, tmp_path / "b", "t", "x")
    assert first["sha256"] == second["sha256"]
    assert first["golden_sha256"] == second["golden_sha256"]


def test_different_seed_gives_different_bytes(tmp_path):
    profile = load_profile(PROFILE)
    assert (
        generate(profile, 1, 500, tmp_path / "a", "t", "x")["sha256"]
        != generate(profile, 2, 500, tmp_path / "b", "t", "x")["sha256"]
    )


def test_sidecar_records_the_generator_version(dataset):
    _, sidecar = dataset
    assert sidecar["generator"]["version"] == __version__
    assert sidecar["visibility"] == "synthetic"


def test_every_message_type_appears(dataset):
    _, sidecar = dataset
    assert sorted(int(t) for t in sidecar["message_counts"]) == list(range(1, 28))


def test_lines_are_time_ordered_and_tag_blocks_have_valid_checksums(dataset):
    out, _ = dataset
    lines = read_lines(out / "t.nmea.zst")
    times = [int(line.split("\t", 1)[0]) for line in lines]
    assert times == sorted(times)
    tagged = [line.split("\t", 1)[1] for line in lines if "\t\\" in line]
    assert tagged
    for text in tagged:
        _, body, sentence = text.split("\\", 2)
        content, _, given = body.rpartition("*")
        assert checksum(content) == given
        assert sentence.startswith("!AIVDM")


def test_every_sentence_has_a_valid_checksum(dataset):
    out, _ = dataset
    for line in read_lines(out / "t.nmea.zst"):
        sentence = line.split("\t", 1)[1].rsplit("\\", 1)[-1]
        content, _, given = sentence[1:].rpartition("*")
        assert checksum(content) == given


def test_golden_records_match_the_decoded_lines(dataset):
    """Reassemble each message from the data file and compare it with its golden record."""
    out, sidecar = dataset
    lines = read_lines(out / "t.nmea.zst")
    golden = {rec["line"]: rec for rec in map(json.loads, read_lines(out / "t.golden.jsonl.zst"))}
    assert len(golden) >= sidecar["generator"]["messages"]
    pending: dict[tuple, list[str]] = {}
    checked = 0
    for number, line in enumerate(lines, start=1):
        sentence = line.split("\t", 1)[1].rsplit("\\", 1)[-1]
        fields = sentence[1:].split("*")[0].split(",")
        total, part, sequence, channel, payload, pad = (
            int(fields[1]),
            int(fields[2]),
            fields[3],
            fields[4],
            fields[5],
            int(fields[6]),
        )
        key = (sequence, channel)
        if total == 1:
            parts = [(payload, pad)]
        else:
            pending.setdefault(key, []).append((payload, pad))
            if part < total:
                continue
            parts = pending.pop(key)
        bits = "".join(dearmor(p, pad if i == len(parts) - 1 else 0) for i, (p, pad) in enumerate(parts))
        type_id, layout, raw = decode(bits)
        expected = {"line": number, "layout": layout, **to_canonical(type_id, layout, raw)}
        assert golden[number] == json.loads(json.dumps(expected)), number
        checked += 1
    assert checked == len(golden)


def test_some_multipart_messages_interleave_with_other_lines(dataset):
    out, _ = dataset
    lines = read_lines(out / "t.nmea.zst")
    firsts = [i for i, line in enumerate(lines) if ",2,1," in line]
    assert any(",2,2," not in lines[i + 1] for i in firsts)
