// aisparser: `new AisParser({checksum}).parse(line)` returns a result object that decodes on demand.
//
// The result holds the message. Each getter decodes its field when the code reads it, and
// can throw. The parser joins multipart messages itself, keyed by sequence ID. A result has a
// `valid` status: VALID, INCOMPLETE (a part of a multipart message), UNSUPPORTED (a type that
// the library does not decode), or INVALID.
//
// Four named runs use this adapter: `aisparser` with the default `checksum: false`, and
// `aisparser-checksum` with `checksum: true`. The `-notags` runs are harness variants: the harness removes
// the tag block from each line before the library sees it. The library itself reads no tag blocks.
//
// The adapter reads every schema field that the library documents for the type
// (`SupportedValues.md` in the package), and renames it. Documented conversions:
// - A not-available number is NaN in the library. It becomes null when the record is written.
// - `offPosInd` is the string IN_POS, OFF_POS, or NA. It becomes true, false, or null.
import { createRequire } from "node:module";

import { ERROR, FieldError, MESSAGE, PENDING, UNSUPPORTED } from "../lib/outcome.mjs";
import { stripTagBlock } from "../lib/tagblock.mjs";

const AisParser = createRequire(import.meta.url)("aisparser");

export const packageName = "aisparser";
export const variants = {
  aisparser: { checksum: false },
  "aisparser-checksum": { checksum: true },
  "aisparser-notags": { checksum: false, stripTags: true },
  "aisparser-checksum-notags": { checksum: true, stripTags: true },
};

const OFF_POSITION = { IN_POS: false, OFF_POS: true, NA: null };
const offPosition = (value) => OFF_POSITION[value];

const HEADER = [["message_type", "aisType"], ["repeat", "repeatInd"], ["mmsi"]];
const DIMENSIONS = [
  ["dim_bow", "dimToBow"], ["dim_stern", "dimToStern"], ["dim_port", "dimToPort"], ["dim_starboard", "dimToStbrd"],
];
const POSITION = [["position_accuracy", "posAccuracy"], ["lon", "longitude"], ["lat", "latitude"]];
const MOTION = [["sog"], ["cog"], ["true_heading", "heading"], ["timestamp", "utcTsSec"]];

const CLASS_A = [...HEADER, ["nav_status", "navStatus"], ...POSITION, ...MOTION];
const BASE_STATION = [
  ...HEADER, ["year", "utcYear"], ["month", "utcMonth"], ["day", "utcDay"], ["hour", "utcHour"],
  ["minute", "utcMinute"], ["second", "utcSecond"], ...POSITION, ["epfd"],
];
const STATIC_VOYAGE = [
  ...HEADER, ["ais_version", "aisVer"], ["imo"], ["callsign", "callSign"], ["name"], ["ship_type", "shipType"],
  ...DIMENSIONS, ["epfd"], ["eta_month", "etaMonth"], ["eta_day", "etaDay"], ["eta_hour", "etaHour"],
  ["eta_minute", "etaMinute"], ["draught"], ["destination"],
];
const BINARY_BROADCAST = [...HEADER, ["dac"], ["fid"]];
const SAR = [
  ...HEADER, ["altitude"], ["sog"], ...POSITION, ["cog"], ["timestamp", "utcTsSec"],
  ["altitude_sensor", "altitudeSensor"], ["dte"], ["assigned", "assignedMode"], ["raim"],
];
const TEXT = [...HEADER, ["text"]];
const CLASS_B = [...HEADER, ...POSITION, ...MOTION];
const CLASS_B_EXTENDED = [
  ...HEADER, ...POSITION, ...MOTION, ["name"], ["ship_type", "shipType"], ...DIMENSIONS, ["epfd"],
];
const ATON = [
  ...HEADER, ["aton_type", "aidType"], ["name"], ["name_extension", "nameExt"], ...POSITION, ...DIMENSIONS,
  ["epfd"], ["timestamp", "utcTsSec"], ["off_position", "offPosInd", offPosition],
];
const STATIC_24_A = [...HEADER, ["part_number", "partNo"], ["name"]];
const STATIC_24_B = [
  ...HEADER, ["part_number", "partNo"], ["ship_type", "shipType"], ["vendor_id", "vendorId"],
  ["callsign", "callSign"], ["mothership_mmsi", "mothershipMmsi"], ...DIMENSIONS,
];
const LONG_RANGE = [...HEADER, ["position_accuracy", "posAccuracy"], ["nav_status", "navStatus"], ["lon", "longitude"],
  ["lat", "latitude"], ["sog"], ["cog"]];

const FIELDS = {
  1: CLASS_A, 2: CLASS_A, 3: CLASS_A, 4: BASE_STATION, 5: STATIC_VOYAGE, 8: BINARY_BROADCAST, 9: SAR, 14: TEXT,
  18: CLASS_B, 19: CLASS_B_EXTENDED, 21: ATON, 27: LONG_RANGE,
};

function read(native, name, source, transform) {
  let value;
  try {
    value = native[source];
  } catch (error) {
    throw new FieldError(source, error);
  }
  return transform ? transform(value) : value;
}

function convert(native) {
  let table = FIELDS[native.aisType];
  if (native.aisType === 24) table = native.partNo === 0 ? STATIC_24_A : STATIC_24_B;
  const record = {};
  for (const [name, source = name, transform] of table) record[name] = read(native, name, source, transform);
  return record;
}

function outcome(native) {
  switch (native.valid) {
    case "VALID":
      return MESSAGE;
    case "INCOMPLETE":
      return PENDING;
    case "UNSUPPORTED":
      return native.aisType > 0 ? UNSUPPORTED : ERROR;
    default:
      return ERROR;
  }
}

export function create(options) {
  const parser = new AisParser({ checksum: options.checksum });
  const prepare = options.stripTags ? stripTagBlock : (line) => line;
  return {
    parse: (line) => parser.parse(prepare(line)),
    outcome,
    convert,
    failure: (native) => ({ text: native.errMsg, name: "Error" }),
    unsupportedType: (native) => native.aisType,
  };
}
