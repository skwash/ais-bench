// ais-nmea-decoder: `new AisDecoder().parse(line)` joins two-part messages itself.
//
// The library returns a result object with short field names. A result has a status:
// `decoded` (all fields are set), `pending` (part 1 of a two-part message), or `error`.
// The adapter renames fields to the common schema and converts no values. Units are the
// ones that the library documents: degrees, knots, meters. The library reports a type that
// it does not decode (6, 7, 8, ...) as an `error` result, so the adapter does the same.
//
// The library joins the type 21 name with its extension and drops the boundary, so the
// adapter cannot split them. It leaves both in `name`.
import { AisDecoder } from "ais-nmea-decoder";

import { ERROR, MESSAGE, PENDING } from "../lib/outcome.mjs";
import { stripTagBlock } from "../lib/tagblock.mjs";

export const packageName = "ais-nmea-decoder";
// `ais-nmea-decoder-notags` is a harness variant: the harness removes the tag block from each line before the
// library sees it. The library itself reads no tag blocks.
export const variants = { "ais-nmea-decoder": {}, "ais-nmea-decoder-notags": { stripTags: true } };

const HEADER = [["message_type", "mtype"], ["repeat"], ["mmsi"]];
const DIMENSIONS = [["dim_bow", "dimA"], ["dim_stern", "dimB"], ["dim_port", "dimC"], ["dim_starboard", "dimD"]];
const POSITION = [["lon"], ["lat"], ["sog"], ["cog"]];

const CLASS_A = [...HEADER, ["nav_status", "nav"], ...POSITION, ["true_heading", "hdg"], ["timestamp", "utc"], ["maneuver", "smi"]];
const CLASS_B = [
  ...HEADER, ["position_accuracy", "accuracy"], ...POSITION, ["true_heading", "hdg"], ["timestamp", "utc"], ["dsc"],
];
const CLASS_B_EXTENDED = [
  ...HEADER, ...POSITION, ["true_heading", "hdg"], ["timestamp", "utc"], ["name"], ["ship_type", "type"], ...DIMENSIONS,
];
const BASE_STATION = [...HEADER, ["lon"], ["lat"]];
const STATIC_VOYAGE = [
  ...HEADER, ["ais_version", "ver"], ["imo"], ["callsign", "sign"], ["name"], ["ship_type", "type"], ...DIMENSIONS,
  ["eta_month", "etaMo"], ["eta_day", "etaDy"], ["eta_hour", "etaHr"], ["eta_minute", "etaMn"],
  ["draught", "draft"], ["destination", "dest"],
];
const SAR = [...HEADER, ["altitude", "alt"], ...POSITION];
const ATON = [
  ...HEADER, ["aton_type", "type"], ["name"], ["lon"], ["lat"], ...DIMENSIONS, ["timestamp", "utc"],
];
const STATIC_24_A = [...HEADER, ["part_number", "part"], ["name"]];
const STATIC_24_B = [
  ...HEADER, ["part_number", "part"], ["ship_type", "type"], ["callsign", "sign"], ["mothership_mmsi", "mother"],
  ...DIMENSIONS,
];
const LONG_RANGE = [...HEADER, ["nav_status", "nav"], ...POSITION];
const TEXT = [...HEADER, ["text"]];

const FIELDS = {
  1: CLASS_A, 2: CLASS_A, 3: CLASS_A, 4: BASE_STATION, 5: STATIC_VOYAGE, 9: SAR, 11: BASE_STATION, 14: TEXT,
  18: CLASS_B, 19: CLASS_B_EXTENDED, 21: ATON, 27: LONG_RANGE,
};

function convert(native) {
  const table = native.mtype === 24 ? (native.part === 0 ? STATIC_24_A : STATIC_24_B) : FIELDS[native.mtype];
  const record = {};
  for (const [name, source = name] of table) {
    const value = native[source];
    if (value !== undefined) record[name] = value;
  }
  return record;
}

export function create(options = {}) {
  const prepare = options.stripTags ? stripTagBlock : (line) => line;
  const decoder = new AisDecoder();
  return {
    parse: (line) => decoder.parse(prepare(line)),
    outcome(native) {
      if (native.status === "decoded") return MESSAGE;
      return native.status === "pending" ? PENDING : ERROR;
    },
    convert,
    failure: (native) => ({ text: native.error, name: "Error" }),
  };
}
