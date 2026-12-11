// Read a dataset in the common format (docs/dataset-format.md) as latin-1 strings.
// Latin-1 maps each byte to one character, so a raw line keeps every byte.
import { execFileSync } from "node:child_process";

export function readLines(prefix) {
  const data = execFileSync("zstd", ["-dc", "--", `${prefix}.nmea.zst`], { maxBuffer: 2 ** 31 - 1 }).toString("latin1");
  const lines = data.split("\n");
  lines.pop(); // The data ends with a newline.
  for (let index = 0; index < lines.length; index++) {
    const line = lines[index];
    const tab = line.indexOf("\t");
    lines[index] = tab < 0 ? line : line.slice(tab + 1);
  }
  return lines;
}

export function readJsonLines(path) {
  const text = execFileSync("zstd", ["-dc", "--", path], { maxBuffer: 2 ** 31 - 1 }).toString("utf8");
  return text.split("\n").filter(Boolean).map((line) => JSON.parse(line));
}
