import random

import pytest

from ais_bench.generator.bits import BitReader, BitWriter, armor, dearmor
from ais_bench.generator.encode import decode, encode, to_canonical
from ais_bench.generator.nmea import checksum, sentences
from ais_bench.generator.sample import uniform_raw
from ais_bench.generator.schema import MESSAGE_SCHEMAS, Kind

ALL_LAYOUTS = [(t, layout.name) for t, s in MESSAGE_SCHEMAS.items() for layout in s.layouts]

# A type 1 sentence that libais and pyais both decode to the same values.
TYPE_1_PAYLOAD = "13u?etPv2;0n:dDPwUM1U1Cb069D"


def test_bit_writer_and_reader_round_trip():
    writer = BitWriter()
    writer.write_uint(5, 6)
    writer.write_int(-3, 8)
    writer.write_text("AB 1", 24)
    reader = BitReader(writer.to_bitstring())
    assert reader.read_uint(6) == 5
    assert reader.read_int(8) == -3
    assert reader.read_text(24) == "AB 1"


def test_armor_round_trip_for_every_pad():
    rng = random.Random(1)
    for length in range(1, 80):
        bitstring = "".join(rng.choice("01") for _ in range(length))
        payload, pad = armor(bitstring)
        assert dearmor(payload, pad) == bitstring


def test_checksum_matches_a_known_sentence():
    assert checksum("AIVDM,1,1,,A,13u?etPv2;0n:dDPwUM1U1Cb069D,0") == "24"


def test_reference_decoder_reads_a_real_type_1_message():
    type_id, layout, raw = decode(dearmor(TYPE_1_PAYLOAD, 0))
    canonical = to_canonical(type_id, layout, raw)
    assert (type_id, canonical["mmsi"], canonical["true_heading"], canonical["timestamp"]) == (1, 265547250, 41, 53)
    assert canonical["sog"] == pytest.approx(13.9)
    assert canonical["lon"] == pytest.approx(11.832977, abs=1e-6)
    assert canonical["lat"] == pytest.approx(57.660353, abs=1e-6)


def test_encoding_the_decoded_real_message_reproduces_the_payload():
    bitstring = dearmor(TYPE_1_PAYLOAD, 0)
    type_id, layout, raw = decode(bitstring)
    assert armor(encode(type_id, layout, raw)) == (TYPE_1_PAYLOAD, 0)


@pytest.mark.parametrize(("type_id", "layout_name"), ALL_LAYOUTS, ids=lambda v: str(v))
def test_every_layout_round_trips(type_id, layout_name):
    layout = MESSAGE_SCHEMAS[type_id].layout(layout_name)
    rng = random.Random(type_id * 1000 + len(layout_name))
    for _ in range(25):
        raw = uniform_raw(layout, rng)
        bitstring = encode(type_id, layout_name, raw)
        decoded_type, decoded_layout, decoded = decode(bitstring)
        assert (decoded_type, decoded_layout) == (type_id, layout_name)
        for field in layout.fields:
            if field.name in raw:
                expected = raw[field.name]
                if field.kind is Kind.TEXT:
                    expected = expected.rstrip("@").rstrip(" ")
                assert decoded[field.name] == expected, field.name


def test_multipart_sentences_carry_pad_on_the_last_fragment_only():
    bitstring = encode(5, "static_voyage", uniform_raw(MESSAGE_SCHEMAS[5].layouts[0], random.Random(3)))
    lines = sentences(bitstring, sequence_id=7)
    assert len(lines) == 2
    assert lines[0].startswith("!AIVDM,2,1,7,A,")
    assert lines[0].split("*")[0].endswith(",0")
    assert lines[1].startswith("!AIVDM,2,2,7,A,")


def test_multipart_message_needs_a_sequence_id():
    bitstring = "0" * 424
    with pytest.raises(ValueError):
        sentences(bitstring)
