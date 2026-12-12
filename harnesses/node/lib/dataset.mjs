// Read a dataset in the common format (docs/dataset-format.md) as latin-1 strings.
// Latin-1 maps each byte to one character, so a raw line keeps every byte.
import { execFileSync } from "node:child_process";
import { closeSync, mkdtempSync, openSync, readSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const CHUNK_BYTES = 64 * 1024 * 1024;

// A dataset can be larger than one JavaScript string or one child-process buffer, so the lines are decoded
// from a temporary file in chunks.
export function readLines(prefix) {
  const directory = mkdtempSync(join(tmpdir(), "ais-bench-"));
  const raw = join(directory, "lines");
  try {
    const out = openSync(raw, "w");
    try {
      execFileSync("zstd", ["-dc", "--", `${prefix}.nmea.zst`], { stdio: ["ignore", out, "inherit"] });
    } finally {
      closeSync(out);
    }
    return splitLines(raw);
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
}

function splitLines(path) {
  const lines = [];
  const input = openSync(path, "r");
  const buffer = Buffer.allocUnsafe(CHUNK_BYTES);
  let carry = Buffer.alloc(0);
  try {
    for (;;) {
      const read = readSync(input, buffer, 0, CHUNK_BYTES, null);
      if (read === 0) break;
      const chunk = carry.length ? Buffer.concat([carry, buffer.subarray(0, read)]) : buffer.subarray(0, read);
      const end = chunk.lastIndexOf(10) + 1; // Keep an unfinished last line for the next chunk.
      if (end > 0) addLines(lines, chunk.toString("latin1", 0, end));
      carry = Buffer.from(chunk.subarray(end));
    }
  } finally {
    closeSync(input);
  }
  return lines;
}

function addLines(lines, text) {
  let start = 0;
  while (start < text.length) {
    const end = text.indexOf("\n", start);
    const tab = text.indexOf("\t", start);
    // The receive time ends at the first tab of the line. A line without a tab stays whole.
    const from = tab >= 0 && tab < end ? tab + 1 : start;
    lines.push(text.slice(from, end));
    start = end + 1;
  }
}

export function readJsonLines(path) {
  const text = execFileSync("zstd", ["-dc", "--", path], { maxBuffer: 2 ** 31 - 1 }).toString("utf8");
  return text.split("\n").filter(Boolean).map((line) => JSON.parse(line));
}
