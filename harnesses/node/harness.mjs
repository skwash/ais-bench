// Node harness for the AIS parser benchmark. See docs/design.md ("Node harnesses").
//
// Usage: node --expose-gc harness.mjs <library> <mode> [options]
//   info                                   Print the library version and build block as JSON.
//   records --dataset PREFIX --out FILE    Write one record per message, in the format of `ais-bench decode`.
//   bench   --dataset PREFIX [--warmup N] [--latency]
//                                          One fresh process: warm up, then time one parse pass and one
//                                          extract pass. Print one JSON object.
//   cases   --dataset PREFIX --start N     Decode adversarial cases from case N, one JSON line per case.
//
// <library> is ais-nmea-decoder or aisparser. Every mode takes the input options:
//   --tags as-is|stripped                  `stripped` removes the tag block from each line once, before any
//                                          timer starts (default as-is).
//   --checksum default|enforce|ignore      The checksum mode that the adapter sets (default `default`). An adapter
//                                          rejects a mode that the library cannot set.
import { createHash } from "node:crypto";
import { closeSync, openSync, readFileSync, writeSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { readJsonLines, readLines } from "./lib/dataset.mjs";
import { MESSAGE } from "./lib/outcome.mjs";
import { parseRecord, toAsciiJson } from "./lib/records.mjs";
import { stripTagBlock } from "./lib/tagblock.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));
const ADAPTERS = { "ais-nmea-decoder": "ais-nmea-decoder", aisparser: "aisparser" };
const TAG_MODES = ["as-is", "stripped"];
const CHECKSUM_MODES = ["default", "enforce", "ignore"];
const RECORD_BATCH = 50000; // A dataset can hold more records than one JavaScript string can.
const SINK = { total: 0 }; // Keeps the extract work alive for the optimizer.

function parseArguments(argv) {
  const [library, mode, ...rest] = argv;
  const options = { library, mode, warmup: 2, latency: false, tags: "as-is", checksum: "default" };
  for (let index = 0; index < rest.length; index++) {
    const key = rest[index];
    if (key === "--latency") options.latency = true;
    else if (key === "--dataset") options.dataset = rest[++index];
    else if (key === "--out") options.out = rest[++index];
    else if (key === "--start") options.start = Number(rest[++index]);
    else if (key === "--warmup") options.warmup = Number(rest[++index]);
    else if (key === "--tags") options.tags = rest[++index];
    else if (key === "--checksum") options.checksum = rest[++index];
    else throw new Error(`unknown argument ${key}`);
  }
  if (!ADAPTERS[library]) throw new Error(`unknown library ${library}`);
  if (!TAG_MODES.includes(options.tags)) throw new Error(`unknown --tags ${options.tags}`);
  if (!CHECKSUM_MODES.includes(options.checksum)) throw new Error(`unknown --checksum ${options.checksum}`);
  return options;
}

function buildInfo(packageName) {
  const lock = readFileSync(join(HERE, "package-lock.json"), "utf8");
  const entry = JSON.parse(lock).packages[`node_modules/${packageName}`];
  const installed = JSON.parse(readFileSync(join(HERE, "node_modules", packageName, "package.json"), "utf8"));
  return {
    library_version: installed.version,
    build: {
      runtime: `node ${process.version}`,
      v8: process.versions.v8,
      flags: process.execArgv.join(" "),
      package: `${packageName}@${installed.version}`,
      package_integrity: entry.integrity,
      lockfile_sha256: createHash("sha256").update(lock).digest("hex"),
    },
  };
}

function seconds(start) {
  return Number(process.hrtime.bigint() - start) / 1e9;
}

function cpuSeconds(start) {
  const used = process.cpuUsage(start);
  return (used.user + used.system) / 1e6;
}

function timedPass(run, lines) {
  global.gc();
  const wallStart = process.hrtime.bigint();
  const cpuStart = process.cpuUsage();
  const messages = run(lines);
  return { wall_s: seconds(wallStart), cpu_s: cpuSeconds(cpuStart), messages };
}

function parsePass(adapter, options) {
  return (lines) => {
    const decoder = adapter.create(options);
    let messages = 0;
    for (let index = 0; index < lines.length; index++) {
      if (decoder.outcome(decoder.parse(lines[index])) === MESSAGE) messages++;
    }
    return messages;
  };
}

function extractPass(adapter, options) {
  return (lines) => {
    const decoder = adapter.create(options);
    let messages = 0;
    let sink = 0;
    for (let index = 0; index < lines.length; index++) {
      const native = decoder.parse(lines[index]);
      if (decoder.outcome(native) !== MESSAGE) continue;
      messages++;
      try {
        for (const _ in decoder.convert(native)) sink++;
      } catch {
        sink--;
      }
    }
    SINK.total += sink;
    return messages;
  };
}

function latency(adapter, options, lines) {
  const decoder = adapter.create(options);
  const gaps = [];
  let previous = performance.now();
  for (const line of lines) {
    if (decoder.outcome(decoder.parse(line)) !== MESSAGE) continue;
    const now = performance.now();
    gaps.push(now - previous);
    previous = performance.now();
  }
  gaps.sort((a, b) => a - b);
  if (!gaps.length) return { samples: 0 };
  const percentile = (p) => Math.round(gaps[Math.floor((p / 100) * (gaps.length - 1))] * 1e5) / 100;
  return {
    samples: gaps.length,
    p50_us: percentile(50),
    p90_us: percentile(90),
    p99_us: percentile(99),
    p999_us: percentile(99.9),
    max_us: Math.round(gaps[gaps.length - 1] * 1e5) / 100,
  };
}

function peakRssMb() {
  return Math.round((process.resourceUsage().maxRSS / 1024) * 10) / 10;
}

function currentRssMb() {
  return Math.round((process.memoryUsage.rss() / 1048576) * 10) / 10;
}

async function bench(adapter, variant, settings, lines, importSeconds, loadSeconds) {
  const parse = parsePass(adapter, variant);
  const extract = extractPass(adapter, variant);
  const rssBefore = currentRssMb();
  for (let pass = 0; pass < settings.warmup; pass++) parse(lines);
  const parseRun = timedPass(parse, lines);
  const peakAfterParse = peakRssMb();
  for (let pass = 0; pass < settings.warmup; pass++) extract(lines);
  const extractRun = timedPass(extract, lines);
  return {
    import_seconds: importSeconds,
    load_seconds: loadSeconds,
    rss_before_mb: rssBefore,
    peak_rss_after_parse_mb: peakAfterParse,
    parse: parseRun,
    extract: extractRun,
    ...(settings.latency ? { latency: latency(adapter, variant, lines) } : {}),
  };
}

function writeRecords(adapter, options, packageName, lines, path) {
  const decoder = adapter.create(options);
  const fd = openSync(path, "w");
  let batch = [];
  try {
    for (let index = 0; index < lines.length; index++) {
      const record = parseRecord(index + 1, lines[index], decoder, packageName);
      if (record) batch.push(toAsciiJson(record));
      if (batch.length >= RECORD_BATCH) {
        writeSync(fd, `${batch.join("\n")}\n`);
        batch = [];
      }
    }
    if (batch.length) writeSync(fd, `${batch.join("\n")}\n`);
  } finally {
    closeSync(fd);
  }
}

// The supervisor in `ais_bench.robustness.supervise` reads one JSON line per case.
function runCases(adapter, options, packageName, lines, cases, start) {
  for (const entry of cases.slice(start)) {
    const first = entry.first_line - 1;
    const caseLines = lines.slice(first, first + entry.lines);
    const began = performance.now();
    const records = decodeAll(adapter, options, packageName, caseLines);
    const result = { case: entry.case, records, seconds: Math.round(performance.now() - began) / 1000 };
    if (entry.clean_lines?.length) {
      result.baseline = decodeAll(adapter, options, packageName, entry.clean_lines);
    }
    process.stdout.write(`${toAsciiJson(result)}\n`);
  }
}

// A fresh parser for each group of lines, so that one case cannot affect another.
function decodeAll(adapter, options, packageName, lines) {
  const decoder = adapter.create(options);
  const records = [];
  lines.forEach((text, index) => {
    const record = parseRecord(index + 1, text, decoder, packageName);
    if (record) records.push(record);
  });
  return records;
}

async function main() {
  const options = parseArguments(process.argv.slice(2));
  const packageName = ADAPTERS[options.library];
  const info = buildInfo(packageName);
  if (options.mode === "info") {
    console.log(JSON.stringify(info));
    return;
  }
  const importStart = process.hrtime.bigint();
  const adapter = await import(`./adapters/${packageName}.mjs`);
  const importSeconds = seconds(importStart);
  const variant = adapter.resolveOptions(options.checksum);
  const loadStart = process.hrtime.bigint();
  const loaded = readLines(options.dataset);
  const lines = options.tags === "stripped" ? loaded.map(stripTagBlock) : loaded;
  const loadSeconds = seconds(loadStart);
  if (options.mode === "records") {
    writeRecords(adapter, variant, packageName, lines, options.out);
  } else if (options.mode === "bench") {
    console.log(JSON.stringify(await bench(adapter, variant, options, lines, importSeconds, loadSeconds)));
  } else if (options.mode === "cases") {
    runCases(adapter, variant, packageName, lines, readJsonLines(`${options.dataset}.cases.jsonl.zst`), options.start ?? 0);
  } else {
    throw new Error(`unknown mode ${options.mode}`);
  }
}

await main();
