# Ruby harness for the AIS parser benchmark. See docs/design.md ("Script harnesses").
#
# Usage: ruby harness.rb <library> <mode> [options]
#   info                                   Print the library version and build block as JSON.
#   records --dataset PREFIX --out FILE    Write one record per message, in the format of `ais-bench decode`.
#   bench   --dataset PREFIX [--warmup N] [--latency]
#                                          One fresh process: warm up, then time one parse pass and one
#                                          extract pass. Print one JSON object.
#   cases   --dataset PREFIX --start N     Decode adversarial cases from case N, one JSON line per case.
#
# <library> is nmea_plus. Every mode takes the input options:
#   --tags as-is|stripped                  `stripped` removes the tag block from each line once, before any
#                                          timer starts (default as-is).
#   --checksum default|enforce|ignore      The checksum mode that the adapter sets (default `default`).
ENV["BUNDLE_GEMFILE"] ||= File.join(__dir__, "Gemfile")
ENV["BUNDLE_PATH"] ||= File.join(__dir__, "vendor/bundle")
require "bundler/setup"
require "digest"
require "json"

require_relative "lib/dataset"
require_relative "lib/records"

LIBRARIES = { "nmea_plus" => ["adapters/nmea_plus_adapter", :NmeaPlusAdapter] }.freeze
TAG_MODES = ["as-is", "stripped"].freeze
CHECKSUM_MODES = ["default", "enforce", "ignore"].freeze

def parse_arguments(argv)
  library, mode, *rest = argv
  options = { library: library, mode: mode, warmup: 2, latency: false, tags: "as-is", checksum: "default", start: 0 }
  until rest.empty?
    key = rest.shift
    case key
    when "--latency" then options[:latency] = true
    when "--dataset" then options[:dataset] = rest.shift
    when "--out" then options[:out] = rest.shift
    when "--start" then options[:start] = Integer(rest.shift)
    when "--warmup" then options[:warmup] = Integer(rest.shift)
    when "--tags" then options[:tags] = rest.shift
    when "--checksum" then options[:checksum] = rest.shift
    else abort "unknown argument #{key}"
    end
  end
  abort "unknown library #{library}" unless LIBRARIES.key?(library)
  abort "unknown --tags #{options[:tags]}" unless TAG_MODES.include?(options[:tags])
  abort "unknown --checksum #{options[:checksum]}" unless CHECKSUM_MODES.include?(options[:checksum])
  options
end

def build_info(package)
  spec = Gem.loaded_specs.fetch(package)
  lock = File.binread(File.join(__dir__, "Gemfile.lock"))
  checksum = lock[/^  #{package} \(#{spec.version}\) sha256=(\h{64})$/, 1]
  {
    library_version: spec.version.to_s,
    build: {
      runtime: "ruby #{RUBY_VERSION}",
      description: RUBY_DESCRIPTION,
      yjit: defined?(RubyVM::YJIT.enabled?) ? RubyVM::YJIT.enabled? : false,
      package: "#{package}@#{spec.version}",
      package_integrity: checksum && "sha256-#{checksum}",
      lockfile_sha256: Digest::SHA256.hexdigest(lock),
    },
  }
end

def clock
  Process.clock_gettime(Process::CLOCK_MONOTONIC)
end

def timed_pass
  GC.start
  wall = clock
  cpu = Process.clock_gettime(Process::CLOCK_PROCESS_CPUTIME_ID)
  messages = yield
  { wall_s: clock - wall, cpu_s: Process.clock_gettime(Process::CLOCK_PROCESS_CPUTIME_ID) - cpu, messages: messages }
end

def parse_pass(adapter, checksum, lines)
  messages = 0
  adapter.each_message(lines, checksum) { |_, native| messages += 1 if adapter.decoded?(native) }
  messages
end

def extract_pass(adapter, checksum, lines)
  messages = 0
  adapter.each_message(lines, checksum) do |_, native|
    next unless adapter.decoded?(native)

    messages += 1
    begin
      adapter.convert(native)
    rescue StandardError
      # The records pass reports this error. The timing pass goes on.
    end
  end
  messages
end

def latency(adapter, checksum, lines)
  gaps = []
  previous = clock
  adapter.each_message(lines, checksum) do |_, native|
    next unless adapter.decoded?(native)

    gaps << (clock - previous)
    previous = clock
  end
  return { samples: 0 } if gaps.empty?

  gaps.sort!
  microseconds = ->(seconds) { (seconds * 1e6).round(2) }
  percentile = ->(p) { microseconds.call(gaps[((p / 100.0) * (gaps.length - 1)).floor]) }
  {
    samples: gaps.length,
    p50_us: percentile.call(50),
    p90_us: percentile.call(90),
    p99_us: percentile.call(99),
    p999_us: percentile.call(99.9),
    max_us: microseconds.call(gaps.last),
  }
end

# Resident memory in MB, `VmRSS` or `VmHWM` of Linux. Elsewhere `ps` gives the current size for both.
def rss_mb(key)
  if File.readable?("/proc/self/status")
    kilobytes = File.read("/proc/self/status")[/^#{key}:\s+(\d+)/, 1].to_i
  else
    kilobytes = IO.popen(["ps", "-o", "rss=", "-p", Process.pid.to_s], &:read).to_i
  end
  (kilobytes / 1024.0).round(1)
end

def bench(adapter, options, lines, import_seconds, load_seconds)
  checksum = options[:checksum]
  rss_before = rss_mb("VmRSS")
  options[:warmup].times { parse_pass(adapter, checksum, lines) }
  parse = timed_pass { parse_pass(adapter, checksum, lines) }
  peak_after_parse = rss_mb("VmHWM")
  options[:warmup].times { extract_pass(adapter, checksum, lines) }
  extract = timed_pass { extract_pass(adapter, checksum, lines) }
  result = {
    import_seconds: import_seconds,
    load_seconds: load_seconds,
    rss_before_mb: rss_before,
    peak_rss_after_parse_mb: peak_after_parse,
    parse: parse,
    extract: extract,
  }
  result[:latency] = latency(adapter, checksum, lines) if options[:latency]
  result
end

def write_records(adapter, checksum, lines, path)
  File.open(path, "wb") do |out|
    adapter.each_message(lines, checksum) do |number, native|
      out.puts(Records.to_json_line(adapter.record(number, native)))
    end
  end
end

# A fresh reader for each group of lines, so that one case cannot affect another.
def decode_all(adapter, checksum, lines)
  records = []
  adapter.each_message(lines, checksum) { |number, native| records << adapter.record(number, native) }
  records
end

# The supervisor in `ais_bench.robustness.supervise` reads one JSON line per case.
def run_cases(adapter, options, lines, cases)
  $stdout.sync = true
  cases.drop(options[:start]).each do |entry|
    case_lines = lines[entry["first_line"] - 1, entry["lines"]]
    began = clock
    records = decode_all(adapter, options[:checksum], case_lines)
    result = { case: entry["case"], records: records, seconds: (clock - began).round(3) }
    clean = entry["clean_lines"]
    if clean && !clean.empty?
      clean_lines = clean.map { |text| "#{text.encode(Encoding::ISO_8859_1).b}\n" }
      result[:baseline] = decode_all(adapter, options[:checksum], clean_lines)
    end
    $stdout.puts(Records.to_json_line(result))
  end
end

def main
  options = parse_arguments(ARGV)
  path, name = LIBRARIES.fetch(options[:library])
  import_start = clock
  require_relative path
  import_seconds = clock - import_start
  adapter = Object.const_get(name)
  return puts(JSON.generate(build_info(options[:library]))) if options[:mode] == "info"

  adapter.check_checksum_mode(options[:checksum])
  load_start = clock
  lines = Dataset.read_lines(options[:dataset])
  lines = lines.map { |line| Dataset.strip_tag_block(line) } if options[:tags] == "stripped"
  load_seconds = clock - load_start
  case options[:mode]
  when "records" then write_records(adapter, options[:checksum], lines, options[:out])
  when "bench" then puts(JSON.generate(bench(adapter, options, lines, import_seconds, load_seconds)))
  when "cases"
    run_cases(adapter, options, lines, Dataset.read_json_lines("#{options[:dataset]}.cases.jsonl.zst"))
  else abort "unknown mode #{options[:mode]}"
  end
end

main
