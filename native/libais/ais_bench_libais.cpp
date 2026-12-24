// Native libais harness: the decoder core without Python bindings.
//
// Reads a dataset in the common format, decodes it with the libais C++ classes, and writes
// one canonical record per decoded message in the JSONL format that `ais-bench score` reads.
// See docs/design.md ("Native harnesses") for the method and its caveats.
//
// Pipeline per line: harness reassembler -> libais CreateAisMsg -> field extraction.
//
// Field names and units follow src/ais_bench/adapters/libais_py_adapter.py. The tables below
// (RENAME, PER_TYPE_RENAME, the dropped keys, the type 21 name split, the type 27 gnss
// inversion, the joined radio status) mirror that adapter, so a difference to the Python
// results comes from the binding or the queue, and not from the harness. The C++ classes hold
// every part of the radio status, so the harness can join it for every message. The binding
// does not, for some type 18 and 26 messages.

#include <time.h>
#include <sys/resource.h>

#include <algorithm>
#include <charconv>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <map>
#include <memory>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

#include "ais.h"
#include "decode_body.h"

#ifndef BUILD_COMPILER
#define BUILD_COMPILER "unknown"
#endif
#ifndef BUILD_FLAGS
#define BUILD_FLAGS ""
#endif
#ifndef LIBAIS_VERSION_STRING
#define LIBAIS_VERSION_STRING "unknown"
#endif
#ifndef LIBAIS_SOURCE_SHA256
#define LIBAIS_SOURCE_SHA256 ""
#endif

namespace {

using std::string;
using std::vector;

// ---------------------------------------------------------------------------------------------
// Input
// ---------------------------------------------------------------------------------------------

// Return the raw input lines (receive time removed). `source` is a dataset prefix, or "-" for
// a decompressed stream on stdin.
vector<string> LoadLines(const string &source) {
  FILE *stream = nullptr;
  if (source == "-") {
    stream = stdin;
  } else {
    const string command = "zstd -dc -- '" + source + ".nmea.zst'";
    stream = popen(command.c_str(), "r");
    if (stream == nullptr) {
      std::fprintf(stderr, "cannot run zstd\n");
      std::exit(2);
    }
  }
  string data;
  char buffer[1 << 16];
  size_t count;
  while ((count = std::fread(buffer, 1, sizeof buffer, stream)) > 0) data.append(buffer, count);
  if (source != "-" && pclose(stream) != 0) {
    std::fprintf(stderr, "zstd failed\n");
    std::exit(2);
  }
  vector<string> lines;
  size_t start = 0;
  while (start < data.size()) {
    size_t end = data.find('\n', start);
    if (end == string::npos) break;  // A final line with no newline byte is not a line.
    const size_t tab = data.find('\t', start);
    const size_t from = (tab != string::npos && tab < end) ? tab + 1 : start;
    lines.emplace_back(data, from, end - from);
    start = end + 1;
  }
  return lines;
}

// ---------------------------------------------------------------------------------------------
// Reassembler (part of the harness, not of libais)
// ---------------------------------------------------------------------------------------------
//
// Rules, shared with native/marlin:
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
  int64_t line;
  string payload;
  int fill_bits;
};

class Reassembler {
 public:
  // Returns true and fills `out` when `raw` completes a message.
  bool Push(const string &raw, int64_t line_number, Assembled *out) {
    size_t begin = 0;
    size_t end = raw.size();
    while (end > begin && (raw[end - 1] == '\r' || raw[end - 1] == '\n')) end--;
    if (begin < end && raw[begin] == '\\') {
      const size_t close = raw.find('\\', begin + 1);
      if (close == string::npos || close >= end) return false;
      begin = close + 1;
    }
    if (end - begin < 7 || raw[begin] != '!' || raw.compare(begin + 3, 3, "VDM") != 0) {
      if (end - begin < 7 || raw[begin] != '!' || raw.compare(begin + 3, 3, "VDO") != 0) return false;
    }
    const size_t star = raw.find('*', begin);
    if (star == string::npos || star >= end) return false;
    uint8_t checksum = 0;
    for (size_t i = begin + 1; i < star; i++) checksum ^= static_cast<uint8_t>(raw[i]);
    if (star + 3 > end) return false;
    char hex[3] = {raw[star + 1], raw[star + 2], 0};
    char *tail = nullptr;
    const long expected = std::strtol(hex, &tail, 16);
    if (*tail != 0 || expected != checksum) return false;

    vector<string> fields;
    size_t from = begin;
    while (true) {
      const size_t comma = raw.find(',', from);
      if (comma == string::npos || comma >= star) {
        fields.emplace_back(raw, from, star - from);
        break;
      }
      fields.emplace_back(raw, from, comma - from);
      from = comma + 1;
    }
    if (fields.size() != 7) return false;
    const int total = ToInt(fields[1]);
    const int number = ToInt(fields[2]);
    const int fill = ToInt(fields[6]);
    if (total < 1 || number < 1 || number > total || fill < 0 || fill > 5) return false;
    if (total == 1) {
      *out = {line_number, fields[5], fill};
      return true;
    }
    if (fields[3].empty()) return false;
    const string key = fields[3] + "," + fields[4];
    if (number == 1) {
      open_[key] = {total, 1, fields[5]};
      return false;
    }
    auto it = open_.find(key);
    if (it == open_.end()) return false;
    Part &part = it->second;
    if (part.total != total || part.last + 1 != number) {
      open_.erase(it);
      return false;
    }
    part.payload += fields[5];
    part.last = number;
    if (number < total) return false;
    *out = {line_number, std::move(part.payload), fill};
    open_.erase(it);
    return true;
  }

 private:
  struct Part {
    int total;
    int last;
    string payload;
  };
  static int ToInt(const string &text) {
    if (text.empty() || text.size() > 3) return -1;
    int value = 0;
    for (char c : text) {
      if (c < '0' || c > '9') return -1;
      value = value * 10 + (c - '0');
    }
    return value;
  }
  std::unordered_map<string, Part> open_;
};

// ---------------------------------------------------------------------------------------------
// Records
// ---------------------------------------------------------------------------------------------

struct Value {
  enum Kind { kInt, kDouble, kBool, kString } kind;
  long long integer;
  double real;
  string text;
};

// An ordered list of (key, value). The libais key names are renamed by `Canonical`.
class Dict {
 public:
  void set(const char *key, int v) { items_.push_back({key, {Value::kInt, v, 0, ""}}); }
  void set(const char *key, bool v) { items_.push_back({key, {Value::kBool, v, 0, ""}}); }
  void set(const char *key, float v) { items_.push_back({key, {Value::kDouble, 0, static_cast<double>(v), ""}}); }
  void set(const char *key, double v) { items_.push_back({key, {Value::kDouble, 0, v, ""}}); }
  void set(const char *key, const string &v) { items_.push_back({key, {Value::kString, 0, 0, v}}); }
  vector<std::pair<string, Value>> items_;
};

const std::unordered_map<string, string> kRename = {
    {"id", "message_type"}, {"repeat_indicator", "repeat"}, {"x", "lon"}, {"y", "lat"},
    {"special_manoeuvre", "maneuver"}, {"imo_num", "imo"}, {"type_and_cargo", "ship_type"},
    {"dim_a", "dim_bow"}, {"dim_b", "dim_stern"}, {"dim_c", "dim_port"}, {"dim_d", "dim_starboard"},
    {"fix_type", "epfd"}, {"alt", "altitude"}, {"alt_sensor", "altitude_sensor"},
    {"assigned_mode", "assigned"}, {"seq_num", "sequence"}, {"retransmitted", "retransmit"},
    {"part_num", "part_number"}, {"off_pos", "off_position"}, {"aton_status", "regional"},
    {"gnss", "gnss_status"},
};

const std::map<int, std::unordered_map<string, string>> kPerTypeRename = {
    {15, {{"mmsi_1", "mmsi1"}, {"msg_1_1", "type1_1"}, {"slot_offset_1_1", "offset1_1"},
          {"dest_msg_1_2", "type1_2"}, {"slot_offset_1_2", "offset1_2"}, {"mmsi_2", "mmsi2"},
          {"msg_2", "type2_1"}, {"slot_offset_2", "offset2_1"}}},
    {16, {{"dest_mmsi_a", "mmsi_a"}, {"inc_a", "increment_a"}, {"dest_mmsi_b", "mmsi_b"},
          {"inc_b", "increment_b"}}},
    {18, {{"unit_flag", "cs_unit"}, {"display_flag", "display"}, {"dsc_flag", "dsc"},
          {"band_flag", "band"}, {"m22_flag", "msg22"}, {"mode_flag", "assigned"}}},
    {22, {{"chan_a", "channel_a"}, {"chan_b", "channel_b"}, {"x1", "ne_lon"}, {"y1", "ne_lat"},
          {"x2", "sw_lon"}, {"y2", "sw_lat"}, {"chan_a_bandwidth", "band_a"},
          {"chan_b_bandwidth", "band_b"}, {"dest_mmsi_1", "dest_mmsi1"}, {"dest_mmsi_2", "dest_mmsi2"}}},
    {23, {{"x1", "ne_lon"}, {"y1", "ne_lat"}, {"x2", "sw_lon"}, {"y2", "sw_lat"},
          {"interval_raw", "report_interval"}, {"quiet", "quiet_time"}}},
};

const int kAtonNameLength = 20;

const string &Canonical(const string &key, int type, const std::unordered_map<string, string> *per_type) {
  if (per_type != nullptr) {
    auto it = per_type->find(key);
    if (it != per_type->end()) return it->second;
  }
  auto it = kRename.find(key);
  return it == kRename.end() ? key : it->second;
}

// `Dict` -> canonical record. Keys are final names.
struct Record {
  vector<std::pair<string, Value>> items;
};

Record ToRecord(Dict &dict, int type) {
  Record record;
  record.items.reserve(dict.items_.size() + 1);
  const std::unordered_map<string, string> *per_type = nullptr;
  auto found = kPerTypeRename.find(type);
  if (found != kPerTypeRename.end()) per_type = &found->second;
  for (auto &item : dict.items_) {
    const string &name = Canonical(item.first, type, per_type);
    if (type == 21 && name == "name") {
      string joined = item.second.text;
      string name_part = joined.substr(0, kAtonNameLength);
      string extension = joined.size() > kAtonNameLength ? joined.substr(kAtonNameLength) : "";
      while (!name_part.empty() && name_part.back() == '@') name_part.pop_back();
      while (!extension.empty() && extension.back() == '@') extension.pop_back();
      record.items.push_back({"name", {Value::kString, 0, 0, name_part}});
      record.items.push_back({"name_extension", {Value::kString, 0, 0, extension}});
      continue;
    }
    if (type == 27 && name == "gnss_status") {
      item.second.integer = !item.second.integer;  // libais sets `gnss` to the inverse of the wire bit.
    }
    record.items.push_back({name, std::move(item.second)});
  }
  return record;
}

// ---------------------------------------------------------------------------------------------
// Field extraction. Key names are the libais names, as the CPython binding exposes them.
// Fields that the Python adapter drops (spares, rate of turn) are not extracted. The communication
// state parts are joined into `radio`.
// ---------------------------------------------------------------------------------------------

#define F(name) d.set(#name, m.name)
#define XY(point, xk, yk) \
  do {                    \
    d.set(xk, (point).lng_deg); \
    d.set(yk, (point).lat_deg); \
  } while (0)

void Header(Dict &d, const libais::AisMsg &m) {
  d.set("id", m.message_id);
  d.set("repeat_indicator", m.repeat_indicator);
  d.set("mmsi", m.mmsi);
}

void Reservations(Dict &d, const libais::Ais20 &m) {
  const int groups = m.group_valid_4 ? 4 : m.group_valid_3 ? 3 : m.group_valid_2 ? 2 : 1;
  const int offsets[4] = {m.offset_1, m.offset_2, m.offset_3, m.offset_4};
  const int slots[4] = {m.num_slots_1, m.num_slots_2, m.num_slots_3, m.num_slots_4};
  const int timeouts[4] = {m.timeout_1, m.timeout_2, m.timeout_3, m.timeout_4};
  const int increments[4] = {m.incr_1, m.incr_2, m.incr_3, m.incr_4};
  static const char *const names[4][4] = {
      {"offset1", "slots1", "timeout1", "increment1"}, {"offset2", "slots2", "timeout2", "increment2"},
      {"offset3", "slots3", "timeout3", "increment3"}, {"offset4", "slots4", "timeout4", "increment4"}};
  for (int n = 0; n < groups; n++) {
    d.set(names[n][0], offsets[n]);
    d.set(names[n][1], slots[n]);
    d.set(names[n][2], timeouts[n]);
    d.set(names[n][3], increments[n]);
  }
}

// The radio status (communication state) of ITU-R M.1371, from the parts that libais decodes.
template <class M>
int Sotdma(const M &m) {
  // The slot time-out decides what the 14-bit sub message holds.
  int sub_message = 0;
  if (m.slot_timeout == 0) {
    sub_message = m.slot_offset;
  } else if (m.slot_timeout == 1) {
    sub_message = m.utc_hour << 9 | m.utc_min << 2 | m.utc_spare;
  } else if (m.slot_timeout % 2 == 0) {
    sub_message = m.slot_number;
  } else {
    sub_message = m.received_stations;
  }
  return m.sync_state << 17 | m.slot_timeout << 14 | sub_message;
}

template <class M>
int Itdma(const M &m) {
  return m.sync_state << 17 | m.slot_increment << 4 | m.slots_to_allocate << 1 | static_cast<int>(m.keep_flag);
}

// Types 9, 18, and 26 have a 20-bit radio status. The first bit selects SOTDMA (0) or ITDMA (1).
template <class M>
int Selected(const M &m) {
  return m.commstate_flag ? (1 << 19 | Itdma(m)) : Sotdma(m);
}

// Returns false when the message has no record shape (an undefined type 24 part).
bool Extract(const libais::AisMsg &base, Dict &d) {
  using namespace libais;
  Header(d, base);
  switch (base.message_id) {
    case 1: case 2: case 3: {
      const auto &m = static_cast<const Ais1_2_3 &>(base);
      F(nav_status); F(sog); F(position_accuracy); XY(m.position, "x", "y"); F(cog);
      F(true_heading); F(timestamp); F(special_manoeuvre); F(raim);
      d.set("radio", m.message_id == 3 ? Itdma(m) : Sotdma(m));
      return true;
    }
    case 4: case 11: {
      const auto &m = static_cast<const Ais4_11 &>(base);
      F(year); F(month); F(day); F(hour); F(minute); F(second); F(position_accuracy);
      XY(m.position, "x", "y"); F(fix_type); F(raim);
      d.set("radio", Sotdma(m));
      return true;
    }
    case 5: {
      const auto &m = static_cast<const Ais5 &>(base);
      F(ais_version); F(imo_num); F(callsign); F(name); F(type_and_cargo); F(dim_a); F(dim_b);
      F(dim_c); F(dim_d); F(fix_type); F(eta_month); F(eta_day); F(eta_hour); F(eta_minute);
      F(draught); F(destination); F(dte);
      return true;
    }
    case 6: {
      const auto &m = static_cast<const Ais6 &>(base);
      F(seq); F(mmsi_dest); F(retransmit); F(dac); F(fi);
      return true;
    }
    case 7: case 13: {
      const auto &m = static_cast<const Ais7_13 &>(base);
      for (size_t i = 0; i < m.dest_mmsi.size(); i++) {
        const string n = std::to_string(i + 1);
        d.set(("mmsi" + n).c_str(), m.dest_mmsi[i]);
        d.set(("sequence" + n).c_str(), m.seq_num[i]);
      }
      return true;
    }
    case 8: {
      const auto &m = static_cast<const Ais8 &>(base);
      F(dac); F(fi);
      return true;
    }
    case 9: {
      const auto &m = static_cast<const Ais9 &>(base);
      F(alt); F(sog); F(position_accuracy); XY(m.position, "x", "y"); F(cog); F(timestamp);
      F(alt_sensor); F(dte); F(assigned_mode); F(raim);
      d.set("radio", Selected(m));
      return true;
    }
    case 10: {
      const auto &m = static_cast<const Ais10 &>(base);
      F(dest_mmsi);
      return true;
    }
    case 12: {
      const auto &m = static_cast<const Ais12 &>(base);
      F(seq_num); F(dest_mmsi); F(retransmitted); F(text);
      return true;
    }
    case 14: {
      const auto &m = static_cast<const Ais14 &>(base);
      F(text);
      return true;
    }
    case 15: {
      const auto &m = static_cast<const Ais15 &>(base);
      F(mmsi_1); F(msg_1_1); F(slot_offset_1_1); F(dest_msg_1_2); F(slot_offset_1_2); F(mmsi_2);
      F(msg_2); F(slot_offset_2);
      return true;
    }
    case 16: {
      const auto &m = static_cast<const Ais16 &>(base);
      F(dest_mmsi_a); F(offset_a); F(inc_a);
      if (m.dest_mmsi_b != -1) {
        F(dest_mmsi_b); F(offset_b); F(inc_b);
      }
      return true;
    }
    case 17: {
      const auto &m = static_cast<const Ais17 &>(base);
      XY(m.position, "x", "y");
      return true;
    }
    case 18: {
      const auto &m = static_cast<const Ais18 &>(base);
      F(sog); F(position_accuracy); XY(m.position, "x", "y"); F(cog); F(true_heading); F(timestamp);
      F(unit_flag); F(display_flag); F(dsc_flag); F(band_flag); F(m22_flag); F(mode_flag); F(raim);
      // A carrier sense unit has a fill value in place of the state.
      d.set("radio", m.commstate_cs_fill_valid ? (m.commstate_flag << 19 | m.commstate_cs_fill) : Selected(m));
      return true;
    }
    case 19: {
      const auto &m = static_cast<const Ais19 &>(base);
      F(sog); F(position_accuracy); XY(m.position, "x", "y"); F(cog); F(true_heading); F(timestamp);
      F(name); F(type_and_cargo); F(dim_a); F(dim_b); F(dim_c); F(dim_d); F(fix_type); F(raim);
      F(dte); F(assigned_mode);
      return true;
    }
    case 20: {
      Reservations(d, static_cast<const Ais20 &>(base));
      return true;
    }
    case 21: {
      const auto &m = static_cast<const Ais21 &>(base);
      F(aton_type); F(name); F(position_accuracy); XY(m.position, "x", "y"); F(dim_a); F(dim_b);
      F(dim_c); F(dim_d); F(fix_type); F(timestamp); F(off_pos); F(aton_status); F(raim);
      F(virtual_aton); F(assigned_mode);
      return true;
    }
    case 22: {
      const auto &m = static_cast<const Ais22 &>(base);
      F(chan_a); F(chan_b); F(txrx_mode); F(power_low);
      if (m.pos_valid) {
        XY(m.position1, "x1", "y1");
        XY(m.position2, "x2", "y2");
      } else {
        F(dest_mmsi_1); F(dest_mmsi_2);
      }
      F(chan_a_bandwidth); F(chan_b_bandwidth); F(zone_size);
      return true;
    }
    case 23: {
      const auto &m = static_cast<const Ais23 &>(base);
      XY(m.position1, "x1", "y1");
      XY(m.position2, "x2", "y2");
      F(station_type); F(type_and_cargo); F(txrx_mode); F(interval_raw); F(quiet);
      return true;
    }
    case 24: {
      const auto &m = static_cast<const Ais24 &>(base);
      F(part_num);
      if (m.part_num == 0) {
        F(name);
      } else if (m.part_num == 1) {
        F(type_and_cargo); F(vendor_id); F(callsign); F(dim_a); F(dim_b); F(dim_c); F(dim_d);
      } else {
        return false;
      }
      return true;
    }
    case 25: {
      const auto &m = static_cast<const Ais25 &>(base);
      if (m.dest_mmsi_valid) F(dest_mmsi);
      if (m.use_app_id) {
        F(dac); F(fi);
      }
      return true;
    }
    case 26: {
      const auto &m = static_cast<const Ais26 &>(base);
      if (m.dest_mmsi_valid) F(dest_mmsi);
      if (m.use_app_id) {
        F(dac); F(fi);
      }
      d.set("radio", Selected(m));
      return true;
    }
    case 27: {
      const auto &m = static_cast<const Ais27 &>(base);
      F(position_accuracy); F(raim); F(nav_status); XY(m.position, "x", "y"); F(sog); F(cog); F(gnss);
      return true;
    }
  }
  return false;
}

// ---------------------------------------------------------------------------------------------
// Decode
// ---------------------------------------------------------------------------------------------

struct Outcome {
  enum Kind { kMessage, kError } kind;
  int64_t line;
  Record record;
  string error;
};

// Calls `sink(line, native)` for each message. `native` is the libais message or null, and
// `error` is a text for a failure. `extract` selects whether fields are converted.
// True when libais returns a message that has a record. An error is not a message, so neither
// the parse nor the extract mode counts it.
bool Decoded(const libais::AisMsg *m) {
  if (m == nullptr || m->had_error()) return false;
  if (m->message_id != 24) return true;
  return static_cast<const libais::Ais24 *>(m)->part_num <= 1;
}

template <class Sink>
size_t Run(const vector<string> &lines, bool extract, Sink &&sink) {
  Reassembler reassembler;
  size_t messages = 0;
  Assembled assembled;
  for (size_t index = 0; index < lines.size(); index++) {
    if (!reassembler.Push(lines[index], static_cast<int64_t>(index + 1), &assembled)) continue;
    std::unique_ptr<libais::AisMsg> message = libais::CreateAisMsg(assembled.payload, assembled.fill_bits);
    messages += Decoded(message.get());
    if (!extract) {
      sink(assembled.line, static_cast<const void *>(message.get()), nullptr);
      continue;
    }
    if (!message) {
      static const string none = "NoMessage: CreateAisMsg returned no message";
      sink(assembled.line, static_cast<const void *>(nullptr), &none);
      continue;
    }
    if (message->had_error()) {
      const string error = string("DecodeError: ") + libais::AIS_STATUS_STRINGS[message->get_error()];
      sink(assembled.line, static_cast<const void *>(nullptr), &error);
      continue;
    }
    Dict dict;
    if (!Extract(*message, dict)) {
      static const string undefined = "NoMessage: message type has no record shape";
      sink(assembled.line, static_cast<const void *>(nullptr), &undefined);
      continue;
    }
    Record record = ToRecord(dict, message->message_id);
    sink(assembled.line, static_cast<const void *>(&record), nullptr);
  }
  return messages;
}

// ---------------------------------------------------------------------------------------------
// Output
// ---------------------------------------------------------------------------------------------

void AppendJsonString(string &out, const string &text) {
  out += '"';
  for (unsigned char c : text) {
    switch (c) {
      case '"': out += "\\\""; break;
      case '\\': out += "\\\\"; break;
      case '\n': out += "\\n"; break;
      case '\r': out += "\\r"; break;
      case '\t': out += "\\t"; break;
      default:
        if (c < 0x20 || c >= 0x7f) {
          char escape[8];
          std::snprintf(escape, sizeof escape, "\\u%04x", c);
          out += escape;
        } else {
          out += static_cast<char>(c);
        }
    }
  }
  out += '"';
}

void AppendValue(string &out, const Value &value) {
  switch (value.kind) {
    case Value::kInt: out += std::to_string(value.integer); break;
    case Value::kBool: out += value.integer ? "true" : "false"; break;
    case Value::kString: AppendJsonString(out, value.text); break;
    case Value::kDouble: {
      char buffer[40];
      auto result = std::to_chars(buffer, buffer + sizeof buffer, value.real);
      string text(buffer, result.ptr);
      if (text.find_first_of(".eEn") == string::npos) text += ".0";
      out += text;
    }
  }
}

void WriteRecords(const vector<string> &lines, const string &path) {
  std::ofstream stream(path, std::ios::binary);
  string row;
  Run(lines, true, [&](int64_t line, const void *native, const string *error) {
    const Record *record = static_cast<const Record *>(native);
    row = "{\"line\":" + std::to_string(line);
    if (error != nullptr) {
      row += ",\"error\":";
      AppendJsonString(row, *error);
      row += ",\"error_module\":\"libais\"";
    } else {
      for (const auto &item : record->items) {
        row += ",\"" + item.first + "\":";
        AppendValue(row, item.second);
      }
    }
    row += "}\n";
    stream << row;
  });
}

// ---------------------------------------------------------------------------------------------
// Timing
// ---------------------------------------------------------------------------------------------

double Seconds(clockid_t clock) {
  timespec now;
  clock_gettime(clock, &now);
  return now.tv_sec + now.tv_nsec * 1e-9;
}

volatile uint64_t g_sink = 0;  // Keeps the optimizer from removing the decode work.

struct Pass {
  double wall;
  double cpu;
  size_t messages;
};

Pass TimedPass(const vector<string> &lines, bool extract) {
  const double wall_start = Seconds(CLOCK_MONOTONIC);
  const double cpu_start = Seconds(CLOCK_PROCESS_CPUTIME_ID);
  uint64_t sink = 0;
  const size_t messages = Run(lines, extract, [&](int64_t line, const void *native, const string *error) {
    sink += static_cast<uint64_t>(line) + (native != nullptr) + (error != nullptr ? error->size() : 0);
  });
  const double cpu = Seconds(CLOCK_PROCESS_CPUTIME_ID) - cpu_start;
  const double wall = Seconds(CLOCK_MONOTONIC) - wall_start;
  g_sink += sink;
  return {wall, cpu, messages};
}

string PassesJson(const vector<Pass> &passes) {
  string out = "[";
  for (size_t i = 0; i < passes.size(); i++) {
    char buffer[200];
    std::snprintf(buffer, sizeof buffer, "%s{\"wall_s\":%.9f,\"cpu_s\":%.9f,\"messages\":%zu}", i ? "," : "",
                  passes[i].wall, passes[i].cpu, passes[i].messages);
    out += buffer;
  }
  return out + "]";
}

string JsonEscaped(const string &text) {
  string out;
  AppendJsonString(out, text);
  return out;
}

void WriteTiming(const vector<string> &lines, const string &path, int repeats, int warmup, double load_seconds) {
  for (int i = 0; i < warmup; i++) TimedPass(lines, false);
  vector<Pass> parse;
  for (int i = 0; i < repeats; i++) parse.push_back(TimedPass(lines, false));
  rusage usage;
  getrusage(RUSAGE_SELF, &usage);
  const double peak_after_parse_mb = usage.ru_maxrss / 1024.0;
  for (int i = 0; i < warmup; i++) TimedPass(lines, true);
  vector<Pass> extract;
  for (int i = 0; i < repeats; i++) extract.push_back(TimedPass(lines, true));

  std::ofstream stream(path);
  stream << "{\"kind\":\"native-timing\",\"harness\":\"libais\",\"lines\":" << lines.size()
         << ",\"library_version\":" << JsonEscaped(LIBAIS_VERSION_STRING)
         << ",\"build\":{\"compiler\":" << JsonEscaped(BUILD_COMPILER) << ",\"flags\":" << JsonEscaped(BUILD_FLAGS)
         << ",\"library_source_sha256\":" << JsonEscaped(LIBAIS_SOURCE_SHA256)
         << ",\"assembler\":\"harness\"}"
         << ",\"load_seconds\":" << load_seconds << ",\"peak_rss_after_parse_mb\":" << peak_after_parse_mb
         << ",\"parse\":" << PassesJson(parse) << ",\"extract\":" << PassesJson(extract) << "}\n";
}

}  // namespace

int main(int argc, char **argv) {
  string dataset, records, timing;
  int repeats = 5, warmup = 1;
  for (int i = 1; i < argc; i++) {
    const string arg = argv[i];
    auto value = [&]() -> string {
      if (i + 1 >= argc) {
        std::fprintf(stderr, "missing value for %s\n", arg.c_str());
        std::exit(2);
      }
      return argv[++i];
    };
    if (arg == "--dataset") dataset = value();
    else if (arg == "--records") records = value();
    else if (arg == "--timing") timing = value();
    else if (arg == "--repeats") repeats = std::atoi(value().c_str());
    else if (arg == "--warmup") warmup = std::atoi(value().c_str());
    else {
      std::fprintf(stderr,
                   "usage: %s --dataset PREFIX|- [--records OUT.jsonl] [--timing OUT.json] [--repeats N] "
                   "[--warmup N]\n",
                   argv[0]);
      return 2;
    }
  }
  if (dataset.empty()) {
    std::fprintf(stderr, "--dataset is required\n");
    return 2;
  }
  const double load_start = Seconds(CLOCK_MONOTONIC);
  const vector<string> lines = LoadLines(dataset);
  const double load_seconds = Seconds(CLOCK_MONOTONIC) - load_start;
  if (!records.empty()) WriteRecords(lines, records);
  if (!timing.empty()) WriteTiming(lines, timing, repeats, warmup, load_seconds);
  return 0;
}
