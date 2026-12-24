//! Native marlin-ais harness: the Rust core crate without the Python bindings.
//!
//! Reads a dataset in the common format, decodes it with `marlin-ais`, and writes one canonical
//! record per decoded message in the JSONL format that `ais-bench score` reads. See
//! docs/design.md ("Native harnesses") for the method and its caveats.
//!
//! Two assemblers:
//! - `harness` (default): the small reassembler below, shared in design with native/libais.
//!   The crate then does armor decode and typed decode (`armor::decode`, `decode_message`).
//! - `crate`: the crate's own pipeline, `AisFragmentParser<Streaming>`. This is the path that
//!   the Python binding calls.
//!
//! Field names and units follow src/ais_bench/adapters/marlin_py_adapter.py.

use std::collections::HashMap;
use std::fmt::Write as _;
use std::io::{Read, Write};
use std::process::{Command, Stdio};
use std::time::Instant;

use marlin_ais::{
    armor, decode_message, AisFragmentParser, AisMessage, AisMessageBody, AisVersion, AltitudeSensor, Dimensions,
    FieldState, Streaming, Timestamp, Type24BExtent,
};

const CHUNK_BYTES: usize = 16 * 1024; // Same feed size as the Python adapter's bulk path.
const ATON_NAME_LENGTH: usize = 20;

// ---------------------------------------------------------------------------------------------
// Input
// ---------------------------------------------------------------------------------------------

/// Raw input lines, receive time removed. `source` is a dataset prefix, or "-" for a
/// decompressed stream on stdin.
fn load_lines(source: &str) -> Vec<Vec<u8>> {
    let mut data = Vec::new();
    if source == "-" {
        std::io::stdin().read_to_end(&mut data).expect("read stdin");
    } else {
        let mut child = Command::new("zstd")
            .args(["-dc", "--"])
            .arg(format!("{source}.nmea.zst"))
            .stdout(Stdio::piped())
            .spawn()
            .expect("run zstd");
        child.stdout.take().expect("pipe").read_to_end(&mut data).expect("read zstd");
        assert!(child.wait().expect("wait zstd").success(), "zstd failed");
    }
    let mut lines = Vec::new();
    let mut start = 0;
    while let Some(offset) = data[start..].iter().position(|&b| b == b'\n') {
        let end = start + offset;
        let from = match data[start..end].iter().position(|&b| b == b'\t') {
            Some(tab) => start + tab + 1,
            None => start,
        };
        lines.push(data[from..end].to_vec());
        start = end + 1;
    }
    lines
}

// ---------------------------------------------------------------------------------------------
// Reassembler (part of the harness, not of marlin-ais)
// ---------------------------------------------------------------------------------------------
//
// Rules, shared with native/libais:
//  1. Strip trailing CR and LF. Skip a leading NMEA tag block (`\...\`).
//  2. Accept only `!xxVDM` and `!xxVDO` sentences with seven comma fields. Check the XOR
//     checksum when the sentence has one. Ignore text after the checksum.
//  3. A sentence with one fragment is a message.
//  4. A multipart message needs a sequence ID. Open parts are keyed by (sequence ID, channel).
//     Fragment 1 opens a part and replaces an open part with the same key. A later fragment
//     must have the next number and the same total, or the open part is dropped and the
//     fragment is ignored. The last fragment completes the message. Its payload is the
//     joined payloads and its fill bits are those of the last fragment.
//  5. The line number of a message is the line of its last fragment.

struct Assembled {
    payload: Vec<u8>,
    fill_bits: u8,
    is_own_ship: bool,
}

struct Part {
    total: u32,
    last: u32,
    payload: Vec<u8>,
}

#[derive(Default)]
struct Reassembler {
    open: HashMap<(Vec<u8>, Vec<u8>), Part>,
}

fn to_int(text: &[u8]) -> Option<u32> {
    if text.is_empty() || text.len() > 3 || !text.iter().all(u8::is_ascii_digit) {
        return None;
    }
    Some(text.iter().fold(0, |v, c| v * 10 + u32::from(c - b'0')))
}

impl Reassembler {
    fn push(&mut self, raw: &[u8]) -> Option<Assembled> {
        let mut begin = 0;
        let mut end = raw.len();
        while end > begin && (raw[end - 1] == b'\r' || raw[end - 1] == b'\n') {
            end -= 1;
        }
        if begin < end && raw[begin] == b'\\' {
            let close = raw[begin + 1..end].iter().position(|&b| b == b'\\')?;
            begin += close + 2;
        }
        let line = &raw[begin..end];
        if line.len() < 7 || line[0] != b'!' || !(&line[3..6] == b"VDM" || &line[3..6] == b"VDO") {
            return None;
        }
        let star = line.iter().position(|&b| b == b'*')?;
        if star + 3 > line.len() {
            return None;
        }
        let checksum = line[1..star].iter().fold(0u8, |a, b| a ^ b);
        let expected = std::str::from_utf8(&line[star + 1..star + 3]).ok().and_then(|h| u8::from_str_radix(h, 16).ok())?;
        if !line[star + 1..star + 3].iter().all(u8::is_ascii_hexdigit) || expected != checksum {
            return None;
        }
        let fields: Vec<&[u8]> = line[..star].split(|&b| b == b',').collect();
        if fields.len() != 7 {
            return None;
        }
        let total = to_int(fields[1])?;
        let number = to_int(fields[2])?;
        let fill = to_int(fields[6])?;
        if total < 1 || number < 1 || number > total || fill > 5 {
            return None;
        }
        let is_own_ship = &line[3..6] == b"VDO";
        let fill_bits = fill as u8;
        if total == 1 {
            return Some(Assembled { payload: fields[5].to_vec(), fill_bits, is_own_ship });
        }
        if fields[3].is_empty() {
            return None;
        }
        let key = (fields[3].to_vec(), fields[4].to_vec());
        if number == 1 {
            self.open.insert(key, Part { total, last: 1, payload: fields[5].to_vec() });
            return None;
        }
        let part = self.open.get_mut(&key)?;
        if part.total != total || part.last + 1 != number {
            self.open.remove(&key);
            return None;
        }
        part.payload.extend_from_slice(fields[5]);
        part.last = number;
        if number < total {
            return None;
        }
        let part = self.open.remove(&key)?;
        Some(Assembled { payload: part.payload, fill_bits, is_own_ship })
    }
}

// ---------------------------------------------------------------------------------------------
// Records
// ---------------------------------------------------------------------------------------------

#[derive(Debug)]
enum V {
    Null,
    I(i64),
    F(f64),
    B(bool),
    S(String),
}

type Record = Vec<(&'static str, V)>;

trait Plain {
    fn plain(self) -> V;
}
impl Plain for u32 {
    fn plain(self) -> V {
        V::I(i64::from(self))
    }
}
impl Plain for bool {
    fn plain(self) -> V {
        V::B(self)
    }
}

/// The value of a field, or `Null` when the field has no value (not available, over range, invalid).
fn state<T, U>(field: FieldState<T>, convert: impl FnOnce(T) -> U) -> V
where
    U: Into<V>,
{
    match field.value() {
        Some(value) => convert(value).into(),
        None => V::Null,
    }
}
impl From<i64> for V {
    fn from(v: i64) -> V {
        V::I(v)
    }
}
impl From<f64> for V {
    fn from(v: f64) -> V {
        V::F(v)
    }
}
impl From<bool> for V {
    fn from(v: bool) -> V {
        V::B(v)
    }
}
impl From<String> for V {
    fn from(v: String) -> V {
        V::S(v)
    }
}

fn int<T: Into<i64>>(field: FieldState<T>) -> V {
    state(field, |v| v.into())
}
fn float(field: FieldState<f32>) -> V {
    state(field, |v| f64::from(v))
}
fn float64(field: FieldState<f64>) -> V {
    state(field, |v| v)
}
fn text(field: FieldState<String>) -> V {
    state(field, |v| v)
}
fn timestamp(field: FieldState<Timestamp>) -> V {
    state(field, |t| match t {
        Timestamp::Second(s) => i64::from(s),
        Timestamp::PositioningStatus(p) => i64::from(p.code()),
    })
}

fn dimensions(d: &Dimensions, record: &mut Record) {
    record.push(("dim_bow", int(d.to_bow_m)));
    record.push(("dim_stern", int(d.to_stern_m)));
    record.push(("dim_port", int(d.to_port_m)));
    record.push(("dim_starboard", int(d.to_starboard_m)));
}

/// Port of `convert` in marlin_py_adapter.py. `None` for a body that the adapter reports as unsupported.
fn to_record(message: &AisMessage) -> Record {
    use AisMessageBody::*;
    let mut r: Record = Vec::with_capacity(24);
    match &message.body {
        Type1(b) | Type2(b) | Type3(b) => {
            let t = match &message.body {
                Type1(_) => 1,
                Type2(_) => 2,
                _ => 3,
            };
            r.push(("message_type", V::I(t)));
            r.push(("mmsi", b.mmsi.plain()));
            r.push(("nav_status", int_code(b.navigation_status.value().map(|v| v.code()))));
            r.push(("sog", float(b.speed_over_ground)));
            r.push(("position_accuracy", b.position_accuracy.plain()));
            r.push(("lon", float64(b.longitude_deg)));
            r.push(("lat", float64(b.latitude_deg)));
            r.push(("cog", float(b.course_over_ground)));
            r.push(("true_heading", int(b.true_heading)));
            r.push(("timestamp", timestamp(b.timestamp)));
            r.push(("maneuver", int_code(b.special_maneuver.value().map(|v| v.code()))));
            r.push(("raim", b.raim.plain()));
            r.push(("radio", b.radio_status.plain()));
        }
        Type5(b) => {
            r.push(("message_type", V::I(5)));
            r.push(("mmsi", b.mmsi.plain()));
            let version = match b.ais_version {
                AisVersion::Itu1371v1 => 0,
                AisVersion::Itu1371v3 => 1,
                AisVersion::Itu1371v5 => 2,
                _ => 3,
            };
            r.push(("ais_version", V::I(version)));
            r.push(("imo", int(b.imo_number)));
            r.push(("callsign", text(b.call_sign.clone())));
            r.push(("name", text(b.vessel_name.clone())));
            r.push(("ship_type", int(b.ship_type)));
            dimensions(&b.dimensions, &mut r);
            r.push(("epfd", int_code(b.epfd.value().map(|v| v.code()))));
            r.push(("eta_month", int(b.eta.month)));
            r.push(("eta_day", int(b.eta.day)));
            r.push(("eta_hour", int(b.eta.hour)));
            r.push(("eta_minute", int(b.eta.minute)));
            r.push(("draught", float(b.draught_m)));
            r.push(("destination", text(b.destination.clone())));
            r.push(("dte", state(b.dte, |v| v)));
        }
        Type9(b) => {
            r.push(("message_type", V::I(9)));
            r.push(("mmsi", b.mmsi.plain()));
            r.push(("altitude", int(b.altitude_m)));
            r.push(("sog", int(b.speed_over_ground)));
            r.push(("position_accuracy", b.position_accuracy.plain()));
            r.push(("lon", float64(b.longitude_deg)));
            r.push(("lat", float64(b.latitude_deg)));
            r.push(("cog", float(b.course_over_ground)));
            r.push(("timestamp", timestamp(b.timestamp)));
            let sensor = match b.altitude_sensor {
                AltitudeSensor::Gnss => 0,
                _ => 1,
            };
            r.push(("altitude_sensor", V::I(sensor)));
            r.push(("dte", b.dte.plain()));
            r.push(("assigned", b.assigned_flag.plain()));
            r.push(("raim", b.raim.plain()));
            r.push(("radio", b.radio_status.plain()));
        }
        Type18(b) => {
            r.push(("message_type", V::I(18)));
            r.push(("mmsi", b.mmsi.plain()));
            r.push(("sog", float(b.speed_over_ground)));
            r.push(("position_accuracy", b.position_accuracy.plain()));
            r.push(("lon", float64(b.longitude_deg)));
            r.push(("lat", float64(b.latitude_deg)));
            r.push(("cog", float(b.course_over_ground)));
            r.push(("true_heading", int(b.true_heading)));
            r.push(("timestamp", timestamp(b.timestamp)));
            r.push(("cs_unit", b.class_b_cs_flag.plain()));
            r.push(("display", b.class_b_display_flag.plain()));
            r.push(("dsc", b.class_b_dsc_flag.plain()));
            r.push(("band", b.class_b_band_flag.plain()));
            r.push(("msg22", b.class_b_message22_flag.plain()));
            r.push(("assigned", b.assigned_flag.plain()));
            r.push(("raim", b.raim.plain()));
            r.push(("radio", b.radio_status.plain()));
        }
        Type19(b) => {
            r.push(("message_type", V::I(19)));
            r.push(("mmsi", b.mmsi.plain()));
            r.push(("sog", float(b.speed_over_ground)));
            r.push(("position_accuracy", b.position_accuracy.plain()));
            r.push(("lon", float64(b.longitude_deg)));
            r.push(("lat", float64(b.latitude_deg)));
            r.push(("cog", float(b.course_over_ground)));
            r.push(("true_heading", int(b.true_heading)));
            r.push(("timestamp", timestamp(b.timestamp)));
            r.push(("name", text(b.vessel_name.clone())));
            r.push(("ship_type", int(b.ship_type)));
            dimensions(&b.dimensions, &mut r);
            r.push(("epfd", int_code(b.epfd.value().map(|v| v.code()))));
            r.push(("raim", b.raim.plain()));
            r.push(("dte", b.dte.plain()));
            r.push(("assigned", b.assigned_flag.plain()));
        }
        Type21(b) => {
            r.push(("message_type", V::I(21)));
            r.push(("mmsi", b.mmsi.plain()));
            r.push(("aton_type", V::I(i64::from(b.aton_type.code()))));
            let joined = b.name.clone().value().unwrap_or_default();
            let (name, extension) = split_aton_name(&joined);
            r.push(("name", V::S(name)));
            r.push(("name_extension", V::S(extension)));
            r.push(("position_accuracy", b.position_accuracy.plain()));
            r.push(("lon", float64(b.longitude_deg)));
            r.push(("lat", float64(b.latitude_deg)));
            dimensions(&b.dimensions, &mut r);
            r.push(("epfd", int_code(b.epfd.value().map(|v| v.code()))));
            r.push(("timestamp", timestamp(b.timestamp)));
            r.push(("off_position", b.off_position.plain()));
            r.push(("regional", V::I(i64::from(b.aton_status))));
            r.push(("raim", b.raim.plain()));
            r.push(("virtual_aton", b.virtual_aton.plain()));
            r.push(("assigned", b.assigned_flag.plain()));
        }
        Type24A(b) => {
            r.push(("message_type", V::I(24)));
            r.push(("mmsi", b.mmsi.plain()));
            r.push(("part_number", V::I(0)));
            r.push(("name", text(b.vessel_name.clone())));
        }
        Type24B(b) => {
            r.push(("message_type", V::I(24)));
            r.push(("mmsi", b.mmsi.plain()));
            r.push(("part_number", V::I(1)));
            r.push(("ship_type", int(b.ship_type)));
            r.push(("vendor_id", text(b.vendor_id.clone())));
            r.push(("callsign", text(b.call_sign.clone())));
            match &b.extent {
                Type24BExtent::MothershipMmsi(mmsi) => r.push(("mothership_mmsi", mmsi.plain())),
                Type24BExtent::Dimensions(d) => dimensions(d, &mut r),
            }
        }
        Other { msg_type, .. } => {
            r.push(("message_type", V::I(i64::from(*msg_type))));
            r.push(("unsupported", V::B(true)));
        }
        _ => r.push(("unsupported", V::B(true))),
    }
    r
}

fn int_code(code: Option<u8>) -> V {
    code.map_or(V::Null, |c| V::I(i64::from(c)))
}

fn split_aton_name(joined: &str) -> (String, String) {
    let cut = joined.len().min(ATON_NAME_LENGTH);
    let (name, extension) = joined.split_at(cut);
    (name.trim_end_matches('@').to_string(), extension.trim_end_matches('@').to_string())
}

// ---------------------------------------------------------------------------------------------
// Decode
// ---------------------------------------------------------------------------------------------

enum Outcome {
    Message(AisMessage),
    Failure(String),
}

/// Calls `sink(line, outcome)` for each message or failure. Returns the message count, without failures.
fn run_harness(lines: &[Vec<u8>], mut sink: impl FnMut(usize, Outcome)) -> usize {
    let mut reassembler = Reassembler::default();
    let mut count = 0;
    for (index, raw) in lines.iter().enumerate() {
        let Some(assembled) = reassembler.push(raw) else { continue };
        let outcome = armor::decode(&assembled.payload, assembled.fill_bits)
            .and_then(|(bits, total)| decode_message(&bits, total, assembled.is_own_ship));
        count += usize::from(outcome.is_ok());
        sink(
            index + 1,
            match outcome {
                Ok(message) => Outcome::Message(message),
                Err(error) => Outcome::Failure(error.to_string()),
            },
        );
    }
    count
}

/// The crate's own pipeline, one line per feed. The line number is the line that completed the message.
fn run_crate_per_line(lines: &[Vec<u8>], mut sink: impl FnMut(usize, Outcome)) -> usize {
    let mut parser = AisFragmentParser::new(Streaming::new());
    let mut count = 0;
    let mut buffer = Vec::new();
    for (index, raw) in lines.iter().enumerate() {
        buffer.clear();
        buffer.extend_from_slice(raw);
        buffer.extend_from_slice(b"\r\n");
        parser.feed(&buffer);
        while let Some(result) = parser.next_message() {
            count += usize::from(result.is_ok());
            sink(
                index + 1,
                match result {
                    Ok(message) => Outcome::Message(message),
                    Err(error) => Outcome::Failure(error.to_string()),
                },
            );
        }
    }
    count
}

/// The crate's own pipeline in 16 KiB chunks, as the Python adapter's bulk path feeds it.
fn run_crate_chunked(lines: &[Vec<u8>], mut sink: impl FnMut(usize, Outcome)) -> usize {
    let mut parser = AisFragmentParser::new(Streaming::new());
    let mut count = 0;
    let mut buffer: Vec<u8> = Vec::with_capacity(CHUNK_BYTES * 2);
    let mut drain = |parser: &mut AisFragmentParser<Streaming>, buffer: &mut Vec<u8>| {
        parser.feed(buffer);
        buffer.clear();
        while let Some(result) = parser.next_message() {
            count += usize::from(result.is_ok());
            sink(
                0,
                match result {
                    Ok(message) => Outcome::Message(message),
                    Err(error) => Outcome::Failure(error.to_string()),
                },
            );
        }
    };
    for raw in lines {
        buffer.extend_from_slice(raw);
        buffer.extend_from_slice(b"\r\n");
        if buffer.len() >= CHUNK_BYTES {
            drain(&mut parser, &mut buffer);
        }
    }
    if !buffer.is_empty() {
        drain(&mut parser, &mut buffer);
    }
    count
}

#[derive(Clone, Copy, PartialEq)]
enum Assembler {
    Harness,
    Crate,
}

// ---------------------------------------------------------------------------------------------
// Output
// ---------------------------------------------------------------------------------------------

fn push_json_string(out: &mut String, text: &str) {
    out.push('"');
    for c in text.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (' '..'\u{7f}').contains(&c) => out.push(c),
            c => {
                let mut units = [0u16; 2];
                for unit in c.encode_utf16(&mut units) {
                    let _ = write!(out, "\\u{unit:04x}");
                }
            }
        }
    }
    out.push('"');
}

fn push_value(out: &mut String, value: &V) {
    match value {
        V::Null => out.push_str("null"),
        V::I(i) => {
            let _ = write!(out, "{i}");
        }
        V::B(b) => out.push_str(if *b { "true" } else { "false" }),
        V::S(s) => push_json_string(out, s),
        V::F(f) => {
            let text = serde_json::to_string(f).unwrap_or_else(|_| "null".into());
            out.push_str(&text);
        }
    }
}

fn write_records(lines: &[Vec<u8>], path: &str) {
    let mut file = std::io::BufWriter::new(std::fs::File::create(path).expect("create records"));
    let mut row = String::new();
    let mut emit = |line: usize, outcome: Outcome| {
        row.clear();
        let _ = write!(row, "{{\"line\":{line}");
        match outcome {
            Outcome::Failure(error) => {
                row.push_str(",\"error\":");
                push_json_string(&mut row, &format!("AisError: {error}"));
                row.push_str(",\"error_module\":\"marlin_ais\"");
            }
            Outcome::Message(message) => {
                for (key, value) in to_record(&message) {
                    let _ = write!(row, ",\"{key}\":");
                    push_value(&mut row, &value);
                }
            }
        }
        row.push_str("}\n");
        file.write_all(row.as_bytes()).expect("write record");
    };
    // The crate pipeline needs the line that completed each message, so records use the per-line feed.
    // The harness pipeline reports the line of the last fragment.
    match ASSEMBLER.with(|a| a.get()) {
        Assembler::Harness => {
            run_harness(lines, &mut emit);
        }
        Assembler::Crate => {
            run_crate_per_line(lines, &mut emit);
        }
    }
    file.flush().expect("flush records");
}

// ---------------------------------------------------------------------------------------------
// Timing
// ---------------------------------------------------------------------------------------------

fn cpu_seconds() -> f64 {
    // CLOCK_PROCESS_CPUTIME_ID through /proc keeps the crate free of libc.
    let stat = std::fs::read_to_string("/proc/self/stat").unwrap_or_default();
    let tail = stat.rsplit(')').next().unwrap_or("");
    let fields: Vec<&str> = tail.split_whitespace().collect();
    let ticks: f64 = fields.get(11).and_then(|v| v.parse::<f64>().ok()).unwrap_or(0.0)
        + fields.get(12).and_then(|v| v.parse::<f64>().ok()).unwrap_or(0.0);
    ticks / 100.0
}

fn peak_rss_mb() -> f64 {
    let status = std::fs::read_to_string("/proc/self/status").unwrap_or_default();
    status
        .lines()
        .find(|l| l.starts_with("VmHWM:"))
        .and_then(|l| l.split_whitespace().nth(1))
        .and_then(|v| v.parse::<f64>().ok())
        .map_or(0.0, |kb| kb / 1024.0)
}

struct Pass {
    wall: f64,
    cpu: f64,
    messages: usize,
}

fn timed_pass(lines: &[Vec<u8>], extract: bool, assembler: Assembler) -> Pass {
    let wall_start = Instant::now();
    let cpu_start = cpu_seconds();
    let mut sink_total: usize = 0;
    let messages = {
        let mut sink = |line: usize, outcome: Outcome| {
            sink_total = sink_total.wrapping_add(line);
            if let Outcome::Message(message) = &outcome {
                if extract {
                    sink_total = sink_total.wrapping_add(to_record(message).len());
                } else {
                    sink_total = sink_total.wrapping_add(1);
                }
            }
        };
        match assembler {
            Assembler::Harness => run_harness(lines, &mut sink),
            Assembler::Crate if extract => run_crate_per_line(lines, &mut sink),
            Assembler::Crate => run_crate_chunked(lines, &mut sink),
        }
    };
    std::hint::black_box(sink_total);
    Pass { wall: wall_start.elapsed().as_secs_f64(), cpu: cpu_seconds() - cpu_start, messages }
}

fn passes_json(passes: &[Pass]) -> String {
    let items: Vec<String> = passes
        .iter()
        .map(|p| format!("{{\"wall_s\":{:.9},\"cpu_s\":{:.9},\"messages\":{}}}", p.wall, p.cpu, p.messages))
        .collect();
    format!("[{}]", items.join(","))
}

fn json_string(text: &str) -> String {
    let mut out = String::new();
    push_json_string(&mut out, text);
    out
}

fn write_timing(lines: &[Vec<u8>], path: &str, repeats: usize, warmup: usize, load_seconds: f64, assembler: Assembler) {
    for _ in 0..warmup {
        timed_pass(lines, false, assembler);
    }
    let parse: Vec<Pass> = (0..repeats).map(|_| timed_pass(lines, false, assembler)).collect();
    let peak = peak_rss_mb();
    for _ in 0..warmup {
        timed_pass(lines, true, assembler);
    }
    let extract: Vec<Pass> = (0..repeats).map(|_| timed_pass(lines, true, assembler)).collect();
    let name = if assembler == Assembler::Harness { "harness" } else { "crate" };
    let body = format!(
        "{{\"kind\":\"native-timing\",\"harness\":\"marlin\",\"lines\":{},\"library_version\":{},\"build\":{{\"compiler\":{},\"flags\":{},\"library_source_sha256\":{},\"assembler\":{}}},\"load_seconds\":{},\"peak_rss_after_parse_mb\":{},\"parse\":{},\"extract\":{}}}\n",
        lines.len(),
        json_string(env!("MARLIN_AIS_VERSION")),
        json_string(env!("BUILD_COMPILER")),
        json_string(env!("BUILD_FLAGS")),
        json_string(option_env!("MARLIN_AIS_CHECKSUM").unwrap_or("see Cargo.lock")),
        json_string(name),
        load_seconds,
        peak,
        passes_json(&parse),
        passes_json(&extract)
    );
    std::fs::write(path, body).expect("write timing");
}

thread_local! {
    static ASSEMBLER: std::cell::Cell<Assembler> = const { std::cell::Cell::new(Assembler::Harness) };
}

fn main() {
    let mut dataset = String::new();
    let (mut records, mut timing) = (String::new(), String::new());
    let (mut repeats, mut warmup) = (5usize, 1usize);
    let mut assembler = Assembler::Harness;
    let mut args = std::env::args().skip(1);
    while let Some(arg) = args.next() {
        let mut value = || args.next().unwrap_or_else(|| panic!("missing value for {arg}"));
        match arg.as_str() {
            "--dataset" => dataset = value(),
            "--records" => records = value(),
            "--timing" => timing = value(),
            "--repeats" => repeats = value().parse().expect("number"),
            "--warmup" => warmup = value().parse().expect("number"),
            "--assembler" => {
                assembler = match value().as_str() {
                    "harness" => Assembler::Harness,
                    "crate" => Assembler::Crate,
                    other => panic!("unknown assembler {other}"),
                }
            }
            _ => {
                eprintln!("usage: ais-bench-marlin --dataset PREFIX|- [--records OUT.jsonl] [--timing OUT.json] [--repeats N] [--warmup N] [--assembler harness|crate]");
                std::process::exit(2);
            }
        }
    }
    if dataset.is_empty() {
        eprintln!("--dataset is required");
        std::process::exit(2);
    }
    ASSEMBLER.with(|a| a.set(assembler));
    let started = Instant::now();
    let lines = load_lines(&dataset);
    let load_seconds = started.elapsed().as_secs_f64();
    if !records.is_empty() {
        write_records(&lines, &records);
    }
    if !timing.is_empty() {
        write_timing(&lines, &timing, repeats, warmup, load_seconds, assembler);
    }
}
