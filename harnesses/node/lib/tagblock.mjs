// Removes a leading NMEA tag block (`\s:...,c:...*hh\`) from a line. The rule is the one that the native
// reassemblers use (native/libais, native/marlin): a line that starts with a backslash loses everything up
// to the next backslash. The sentence after the tag block is not changed, so it keeps its own checksum.
// A line with no closing backslash is not changed, and the library sees it as it is.
export function stripTagBlock(line) {
  if (line.charCodeAt(0) !== 0x5c) return line;
  const close = line.indexOf("\\", 1);
  return close === -1 ? line : line.slice(close + 1);
}
