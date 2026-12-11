import pytest

from ais_bench.generator.schema import MAX_MESSAGE_BITS, MESSAGE_SCHEMAS, Kind

# Total bit lengths from ITU-R M.1371-5 for fixed-length layouts.
FIXED_LENGTHS = {
    (1, "class_a"): 168,
    (2, "class_a"): 168,
    (3, "class_a"): 168,
    (4, "base_station"): 168,
    (5, "static_voyage"): 424,
    (9, "sar_aircraft"): 168,
    (10, "utc_inquiry"): 72,
    (11, "base_station"): 168,
    (15, "bits_88"): 88,
    (15, "bits_110"): 110,
    (15, "bits_160"): 160,
    (16, "one_station"): 96,
    (16, "two_stations"): 144,
    (18, "class_b"): 168,
    (19, "class_b_extended"): 312,
    (20, "reservations_1"): 72,
    (20, "reservations_2"): 104,
    (20, "reservations_3"): 136,
    (20, "reservations_4"): 160,
    (22, "broadcast_area"): 168,
    (22, "addressed_stations"): 168,
    (23, "group"): 160,
    (24, "part_a"): 160,
    (24, "part_b"): 168,
    (24, "part_b_auxiliary"): 168,
    (27, "long_range"): 96,
    (7, "acks_1"): 72,
    (7, "acks_2"): 104,
    (7, "acks_3"): 136,
    (7, "acks_4"): 168,
    (13, "acks_1"): 72,
    (13, "acks_4"): 168,
}


def test_every_type_from_1_to_27_is_defined():
    assert sorted(MESSAGE_SCHEMAS) == list(range(1, 28))


@pytest.mark.parametrize(("key", "expected"), FIXED_LENGTHS.items(), ids=str)
def test_fixed_layout_lengths(key, expected):
    type_id, layout_name = key
    layout = MESSAGE_SCHEMAS[type_id].layout(layout_name)
    assert not layout.has_tail
    assert layout.min_bits == expected


def test_variable_layouts_stay_within_the_slot_limit():
    for schema in MESSAGE_SCHEMAS.values():
        for layout in schema.layouts:
            assert layout.max_bits <= MAX_MESSAGE_BITS, (schema.type_id, layout.name)


def test_type_21_has_a_name_extension_tail():
    layout = MESSAGE_SCHEMAS[21].layout("aton")
    assert layout.min_bits == 272
    assert layout.fields[-1].name == "name_extension"
    assert layout.fields[-1].kind is Kind.TEXT


def test_layout_discriminators_fix_the_message_type():
    for type_id, schema in MESSAGE_SCHEMAS.items():
        for layout in schema.layouts:
            if "message_type" in layout.fixed:
                assert layout.fixed["message_type"] == type_id


def test_header_comes_first():
    for schema in MESSAGE_SCHEMAS.values():
        for layout in schema.layouts:
            names = [f.name for f in layout.fields[:3]]
            assert names[0] == "message_type"
            assert names[2] == "mmsi" or schema.type_id == 21
