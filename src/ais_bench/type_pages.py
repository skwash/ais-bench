"""The message type pages: an index and one page for each of the 27 AIS message types.

A page holds the name and purpose of the type, the field table from `generator/schema.py`, sample messages from the
synthetic dataset with the golden values, and what each library returned for the samples. The samples come from
`type-samples.json` (see `type_samples.py`). Without that file, the pages show everything except the samples.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from html import escape

from ais_bench.generator.schema import MESSAGE_SCHEMAS, Field, Kind, Layout
from ais_bench.message_types import (
    GPSD_URL,
    ITU_URL,
    NAVCEN_URLS,
    TYPE_NUMBERS,
    gpsd_url,
    message_type_link,
    message_type_page,
)
from ais_bench.site import _h2, _h3
from ais_bench.type_info import FIELD_NOTE_PATTERNS, FIELD_NOTES, TYPE_INFO

INDEX_PAGE = "types.html"
VALUE_LIMIT = 60
KIND_TEXT = {
    Kind.UINT: "unsigned integer",
    Kind.INT: "signed integer",
    Kind.BOOL: "flag",
    Kind.TEXT: "6-bit text",
    Kind.RAW: "raw bits",
}
FIELD_MARKS = {"wrong": "wrong", "sentinel": "raw sentinel", "absent": "absent"}
FIELD_CLASSES = {"wrong": "table-danger", "sentinel": "table-warning", "absent": "table-warning"}
OUTCOME_BADGES = {
    "decoded": "success",
    "unsupported": "warning",
    "wrong_type": "danger",
    "error": "danger",
    "crash": "danger",
    "missing": "secondary",
}
OUTCOME_TEXT = {
    "decoded": "decoded",
    "unsupported": "not decoded: unsupported",
    "wrong_type": "not decoded: wrong type",
    "error": "not decoded: error",
    "crash": "not decoded: crash",
    "missing": "not decoded: no output",
}
ERROR_TEXT_LIMIT = 90


def _code(text: str) -> str:
    return f"<code>{escape(text)}</code>"


def _field_note(field: Field, layout: Layout) -> str:
    notes = []
    match = re.fullmatch(r"(mmsi|sequence|offset|slots|timeout|increment)(\d)", field.name)
    base = FIELD_NOTES.get(field.name) or (
        FIELD_NOTE_PATTERNS[match.group(1)].format(n=match.group(2)) if match else ""
    )
    if base:
        notes.append(base)
    if field.name in layout.fixed:
        notes.append(f"Fixed at {layout.fixed[field.name]} in this layout.")
    if field.scale != 1.0:
        notes.append(f"The raw integer divided by {field.scale:g} gives the value.")
    if field.not_available is not None:
        notes.append(f"Raw value {field.not_available} means not available.")
    if field.kind is Kind.TEXT:
        notes.append("Short text is padded with @.")
    if field.is_tail:
        notes.append(f"Variable length, up to {field.max_bits} bits.")
    return " ".join(notes)


def _width(field: Field) -> str:
    if field.is_tail:
        return f"up to {field.max_bits}"
    if field.kind is Kind.TEXT:
        return f"{field.bits} ({field.bits // 6} characters)"
    return str(field.bits)


def _offsets(layout: Layout) -> list[str]:
    """The bit offset of each field. A field after a tail counts back from the end of the message."""
    offsets, position = [], 0
    tail = next((i for i, f in enumerate(layout.fields) if f.is_tail), None)
    for index, field in enumerate(layout.fields):
        if tail is None or index <= tail:
            offsets.append(str(position))
            position += field.bits or 0
        else:
            behind = sum(f.bits or 0 for f in layout.fields[index:])
            offsets.append(f"end - {behind}")
    return offsets


def _field_table(layout: Layout) -> str:
    rows = []
    for field, offset in zip(layout.fields, _offsets(layout), strict=True):
        rows.append(
            f"<tr><td>{_code(field.name)}</td><td>{escape(offset)}</td><td>{escape(_width(field))}</td>"
            f"<td>{escape(KIND_TEXT[field.kind])}</td><td>{escape(field.unit)}</td>"
            f"<td>{escape(_field_note(field, layout))}</td></tr>"
        )
    head = "".join(f'<th scope="col">{name}</th>' for name in ("Field", "Offset", "Bits", "Format", "Unit", "Notes"))
    return (
        '<div class="table-responsive"><table class="table table-sm table-hover align-middle">'
        f"<thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table></div>"
    )


def _length_text(layout: Layout) -> str:
    if layout.min_bits == layout.max_bits:
        return f"{layout.min_bits} bits"
    return f"{layout.min_bits} to {layout.max_bits} bits"


def _fields_section(type_id: int) -> str:
    schema = MESSAGE_SCHEMAS[type_id]
    out = [
        _h2("Fields", "fields"),
        '<p class="note">Offsets count in bits from the start of the message payload. The field names are the names '
        "that the golden file and the adapters use.</p>",
    ]
    for layout in schema.layouts:
        if len(schema.layouts) > 1:
            out.append(_h3(f"Layout {layout.name}", f"layout-{layout.name}"))
        out.append(f'<p class="note">{_length_text(layout)}.</p>' + _field_table(layout))
    return "".join(out)


def _value(value: object) -> str:
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= VALUE_LIMIT else text[: VALUE_LIMIT - 3] + "..."


def _golden_table(golden: dict) -> str:
    rows = "".join(f"<tr><td>{_code(name)}</td><td>{escape(_value(value))}</td></tr>" for name, value in golden.items())
    return (
        '<div class="table-responsive"><table class="table table-sm align-middle sample-table">'
        '<thead><tr><th scope="col">Field</th><th scope="col">Golden value</th></tr></thead>'
        f"<tbody>{rows}</tbody></table></div>"
    )


def _outcome_cell(outcome: dict) -> str:
    kind = outcome["outcome"]
    text = f'<span class="badge text-bg-{OUTCOME_BADGES[kind]} text-wrap">{escape(OUTCOME_TEXT[kind])}</span>'
    if "error" in outcome:
        error = outcome["error"]
        short = error if len(error) <= ERROR_TEXT_LIMIT else error[: ERROR_TEXT_LIMIT - 3] + "..."
        text += f'<div class="note mt-1">{escape(short)}</div>'
    return f"<td>{text}</td>"


def _library_cell(name: str, outcome: dict) -> str:
    if outcome["outcome"] != "decoded":
        return '<td class="text-body-secondary">-</td>'
    record = outcome["record"]
    mark = outcome["fields"].get(name)
    if name not in record:
        return f'<td class="{FIELD_CLASSES["absent"]}"><span class="note">absent</span></td>'
    cell = escape(_value(record[name]))
    if mark in FIELD_MARKS and mark != "absent":
        return f'<td class="{FIELD_CLASSES[mark]}">{cell} <span class="note">{FIELD_MARKS[mark]}</span></td>'
    return f"<td>{cell}</td>"


def _library_table(sample: dict, adapters: list[str], labels: Mapping[str, str]) -> str:
    shown = [a for a in adapters if a in sample["libraries"]]
    if not shown:
        return ""
    outcomes = [sample["libraries"][a] for a in shown]
    head = '<th scope="col">Field</th><th scope="col">Golden</th>' + "".join(
        f'<th scope="col">{labels.get(a, escape(a))}</th>' for a in shown
    )
    rows = ['<tr><th scope="row">Outcome</th><td>golden</td>' + "".join(_outcome_cell(o) for o in outcomes) + "</tr>"]
    for name, value in sample["golden"].items():
        cells = "".join(_library_cell(name, o) for o in outcomes)
        rows.append(f'<tr><th scope="row"><code>{escape(name)}</code></th><td>{escape(_value(value))}</td>{cells}</tr>')
    return (
        '<div class="table-responsive"><table class="table table-sm align-middle sample-table sample-libraries">'
        f"<thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table></div>"
    )


def _sample_card(position: int, sample: dict, adapters: list[str], labels: Mapping[str, str]) -> str:
    parts = f"{len(sample['raw'])} sentences" if len(sample["raw"]) > 1 else "one sentence"
    raw = "\n".join(sample["raw"])
    heading = _h3(f"Sample {position}", f"sample-{position}")
    return (
        f"{heading}"
        f'<div class="card mb-4"><div class="card-header">Layout {_code(sample["layout"])}, {parts}, '
        f'line {sample["line"]} of the synthetic dataset</div><div class="card-body">'
        f'<p class="fw-semibold mb-1">Raw lines</p><pre class="border rounded p-2 small overflow-auto">'
        f"{escape(raw)}</pre>"
        '<p class="fw-semibold mb-1">Golden values and library output</p>'
        '<p class="note">Red cells hold a wrong value. Yellow cells show a missing field or a raw not-available '
        "code that the library did not convert.</p>"
        f"{_library_table(sample, adapters, labels) or _golden_table(sample['golden'])}</div></div>"
    )


def _samples_section(type_id: int, samples: dict | None, adapters: list[str], labels: Mapping[str, str]) -> str:
    out = [_h2("Sample messages", "samples")]
    found = (samples or {}).get("types", {}).get(str(type_id), [])
    if not found:
        return "".join(out) + '<p class="note">This build has no samples for this type.</p>'
    out.append(
        '<p class="note">The samples come from the synthetic dataset. The golden values are the exact values that '
        "the generator encoded. Each library column shows what that library returned for the same message.</p>"
    )
    out += [_sample_card(n, sample, adapters, labels) for n, sample in enumerate(found, start=1)]
    return "".join(out)


def _references_section(type_id: int) -> str:
    items = [
        f'<li class="list-group-item"><a href="{gpsd_url(type_id)}" rel="noopener">gpsd: AIVDM/AIVDO protocol '
        "decoding</a>, the section for this type.</li>",
        f'<li class="list-group-item"><a href="{ITU_URL}" rel="noopener">ITU-R M.1371</a>, the recommendation that '
        "defines the messages. The full text is not free to copy, so this site describes the fields in its own "
        "words.</li>",
    ]
    if type_id in NAVCEN_URLS:
        items.append(
            f'<li class="list-group-item"><a href="{NAVCEN_URLS[type_id]}" rel="noopener">USCG Navigation Center</a>, '
            "the page for this type or its group.</li>"
        )
    position = TYPE_NUMBERS.index(type_id)
    previous = f"{message_type_link(type_id - 1, f'Type {type_id - 1}')}" if position else ""
    following = f"{message_type_link(type_id + 1, f'Type {type_id + 1}')}" if position < len(TYPE_NUMBERS) - 1 else ""
    pager = (
        '<nav class="d-flex justify-content-between mt-4" aria-label="Message types">'
        f'<span>{previous}</span><a href="{INDEX_PAGE}">All message types</a><span>{following}</span></nav>'
    )
    return _h2("References", "references") + f'<ul class="list-group">{"".join(items)}</ul>' + pager


def type_page_body(type_id: int, samples: dict | None, adapters: list[str], labels: Mapping[str, str]) -> str:
    title, purpose = TYPE_INFO[type_id]
    schema = MESSAGE_SCHEMAS[type_id]
    return (
        f"<p>{escape(purpose)}</p>"
        f'<p class="note">Schema name {_code(schema.name)}. The layouts follow ITU-R M.1371-5.</p>'
        + _fields_section(type_id)
        + _samples_section(type_id, samples, adapters, labels)
        + _references_section(type_id)
    )


def index_body(samples: dict | None) -> str:
    sample_counts = {int(t): len(v) for t, v in (samples or {}).get("types", {}).items()}
    rows = []
    for type_id in TYPE_NUMBERS:
        title, _ = TYPE_INFO[type_id]
        schema = MESSAGE_SCHEMAS[type_id]
        low = min(layout.min_bits for layout in schema.layouts)
        high = max(layout.max_bits for layout in schema.layouts)
        length = f"{low}" if low == high else f"{low} to {high}"
        rows.append(
            f"<tr><td>{message_type_link(type_id)}</td><td>{escape(title)}</td><td>{len(schema.layouts)}</td>"
            f"<td>{length}</td><td>{sample_counts.get(type_id, 0)}</td></tr>"
        )
    head = "".join(f'<th scope="col">{name}</th>' for name in ("Type", "Name", "Layouts", "Length in bits", "Samples"))
    return (
        _h2("All message types", "all-types")
        + "<p>AIS has 27 message types. The message type field has 6 bits, so it can hold the values 0 to 63. "
        "ITU-R M.1371-5 defines the types 1 to 27 and reserves the types 28 to 63 for future use. "
        "Each type has its own page with the fields, sample messages, and the output "
        "of each library for the samples. The pages describe the types in our own words. The field layouts follow "
        "ITU-R M.1371-5.</p>"
        + f'<div class="table-responsive"><table class="table table-sm table-hover align-middle table-num">'
        f"<thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table></div>"
        + _h2("References", "references")
        + f'<p>For other descriptions of all types, see <a href="{GPSD_URL}" rel="noopener">the gpsd AIVDM/AIVDO '
        f'page</a> and <a href="{ITU_URL}" rel="noopener">the ITU-R M.1371 recommendation</a>.</p>'
    )


def type_pages(samples: dict | None, adapters: list[str], labels: Mapping[str, str]) -> dict[str, tuple[str, str]]:
    """Return {file name: (title, body)} for the index and the 27 type pages."""
    pages = {INDEX_PAGE: ("Message types", index_body(samples))}
    for type_id in TYPE_NUMBERS:
        title, _ = TYPE_INFO[type_id]
        pages[message_type_page(type_id)] = (
            f"Type {type_id}: {title}",
            type_page_body(type_id, samples, adapters, labels),
        )
    return pages
