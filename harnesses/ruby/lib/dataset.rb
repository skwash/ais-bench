# Read a dataset in the common format (docs/dataset-format.md) as binary strings, so each byte stays intact.
require "json"

module Dataset
  def self.decompress(path)
    result = IO.popen(["zstd", "-dc", "--", path], "rb") { |io| yield io }
    raise "zstd failed on #{path}" unless $?.success?

    result
  end

  # Each line keeps its "\n", as `IO#each_line` gives it to the library. The receive time ends at the first tab.
  def self.read_lines(prefix)
    lines = []
    decompress("#{prefix}.nmea.zst") do |io|
      io.each_line do |line|
        tab = line.index("\t")
        lines << (tab ? line.byteslice(tab + 1, line.bytesize) : line)
      end
    end
    lines
  end

  def self.read_json_lines(path)
    decompress(path) { |io| io.each_line.map { |line| JSON.parse(line.force_encoding(Encoding::UTF_8)) } }
  end

  # The rule of the other harnesses: a line that starts with a backslash loses everything up to the next one.
  def self.strip_tag_block(line)
    return line unless line.getbyte(0) == 0x5c

    close = line.index("\\", 1)
    close ? line.byteslice(close + 1, line.bytesize) : line
  end
end
