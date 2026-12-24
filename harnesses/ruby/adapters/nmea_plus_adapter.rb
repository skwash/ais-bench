# nmea_plus: `SourceDecoder#each_complete_message` reads a stream and assembles multipart messages, and
# `message.ais` gives the payload object. Each reader of that object decodes its field when the code calls it.
#
# A line that the library cannot parse is skipped with no error (`throw_on_parse_fail` is false by default), so it
# gives no record. An exception that leaves the reader, or that `ais` or a getter raises, gives an error record.
# The reader is then started again at the next line, and the parts of a multipart message in progress are lost.
#
# Checksum: the library parses a sentence with a wrong checksum and reports it through `all_checksums_ok?`. With
# `enforce` the adapter rejects such a message. The library reads no tag blocks.
#
# The adapter renames the documented readers to the schema names. Documented conversions:
# - `current_time` (types 4 and 11) and `eta` (type 5) are `Time` objects. The adapter reads their parts.
#   `eta` is nil when the ETA is not available.
# - `dte_ready?` is the negation of the DTE bit. The adapter negates it back.
require "nmea_plus"

require_relative "../lib/records"

module NmeaPlusAdapter
  PACKAGE = "nmea_plus"
  CHECKSUM_MODES = ["default", "enforce", "ignore"].freeze

  class ChecksumError < StandardError; end

  def self.fields(*entries)
    entries.map { |name, source, transform| [name, source || name.to_sym, transform] }.freeze
  end

  NOT = ->(value) { !value }

  HEADER = fields(["message_type"], ["repeat", :repeat_indicator], ["mmsi", :source_mmsi])
  POSITION = fields(["position_accuracy", :position_10m_accuracy?], ["lon", :longitude], ["lat", :latitude])
  MOTION = fields(
    ["sog", :speed_over_ground], ["cog", :course_over_ground], ["true_heading"], ["timestamp", :time_stamp],
  )
  DIMENSIONS = fields(
    ["dim_bow", :ship_dimension_to_bow], ["dim_stern", :ship_dimension_to_stern],
    ["dim_port", :ship_dimension_to_port], ["dim_starboard", :ship_dimension_to_starboard],
  )
  STATION = fields(["epfd", :epfd_type], ["raim", :raim?])
  CLASS_A = HEADER + fields(["nav_status", :navigational_status], ["maneuver", :special_manoeuvre], ["raim", :raim?]) +
    POSITION + MOTION
  # `current_time` is read once for the six date fields. See `convert`.
  BASE_STATION = HEADER + POSITION + STATION
  STATIC_VOYAGE = HEADER + DIMENSIONS + fields(
    ["ais_version"], ["imo", :imo_number], ["callsign"], ["name"], ["ship_type", :ship_cargo_type],
    ["epfd", :epfd_type], ["draught", :static_draught], ["destination"], ["dte", :dte_ready?, NOT],
  )
  ADDRESSED = fields(["sequence", :sequence_number], ["dest_mmsi", :destination_mmsi], ["retransmit", :retransmitted?])
  APPLICATION = fields(["dac", :designated_area_code], ["fid", :functional_id])
  ACKNOWLEDGE = HEADER + (1..4).flat_map do |n|
    fields(["mmsi#{n}", :"ack#{n}_mmsi"], ["sequence#{n}", :"ack#{n}_sequence_number"])
  end.freeze
  SAR = HEADER + POSITION + fields(
    ["altitude", :altitude_meters], ["sog", :speed_over_ground], ["cog", :course_over_ground],
    ["timestamp", :time_stamp], ["dte", :dte_ready?, NOT], ["assigned", :assigned?], ["raim", :raim?],
  )
  INTERROGATION = HEADER + fields(
    ["mmsi1", :interrogation1_mmsi], ["type1_1", :interrogation1_type1], ["offset1_1", :interrogation1_offset1],
    ["type1_2", :interrogation1_type2], ["offset1_2", :interrogation1_offset2], ["mmsi2", :interrogation2_mmsi],
    ["type2_1", :interrogation2_type], ["offset2_1", :interrogation2_offset],
  )
  ASSIGNMENT = HEADER + [["a", 1], ["b", 2]].flat_map do |suffix, n|
    fields(
      ["mmsi_#{suffix}", :"destination#{n}_mmsi"], ["offset_#{suffix}", :"destination#{n}_offset"],
      ["increment_#{suffix}", :"destination#{n}_increment"],
    )
  end.freeze
  CLASS_B = HEADER + POSITION + MOTION
  CLASS_B_STANDARD = CLASS_B + fields(
    ["cs_unit", :cs_unit?], ["display", :display?], ["dsc", :dsc?], ["band", :band?],
    ["msg22", :accept_message_22?], ["assigned", :assigned?], ["raim", :raim?],
  )
  CLASS_B_EXTENDED = CLASS_B + DIMENSIONS + STATION + fields(
    ["name"], ["ship_type", :ship_cargo_type], ["dte", :dte_ready?, NOT], ["assigned", :assigned?],
  )
  RESERVATIONS = HEADER + (1..4).flat_map do |n|
    fields(
      ["offset#{n}"], ["slots#{n}", :"reserved_slots#{n}"], ["timeout#{n}"], ["increment#{n}"],
    )
  end.freeze
  ATON = HEADER + POSITION + DIMENSIONS + STATION + fields(
    ["aton_type", :aid_type], ["name"], ["name_extension"], ["timestamp", :time_stamp],
    ["off_position", :off_position?], ["virtual_aton", :virtual_aid?], ["assigned", :assigned?],
  )
  STATIC_PART = HEADER + fields(["part_number"])
  STATIC_24_A = STATIC_PART + fields(["name"])
  STATIC_24_B = STATIC_PART + fields(
    ["ship_type", :ship_cargo_type], ["vendor_id"], ["unit_model", :model_code], ["serial_number"], ["callsign"],
  )
  STATIC_24_B_VESSEL = STATIC_24_B + DIMENSIONS
  STATIC_24_B_AUXILIARY = STATIC_24_B + fields(["mothership_mmsi"])
  LONG_RANGE = HEADER + fields(
    ["position_accuracy", :position_10m_accuracy?], ["raim", :raim?], ["nav_status", :navigational_status],
    ["lon", :longitude], ["lat", :latitude], ["sog", :speed_over_ground], ["cog", :course_over_ground],
    ["gnss_status", :gnss?],
  )

  TABLES = {
    1 => CLASS_A, 2 => CLASS_A, 3 => CLASS_A, 4 => BASE_STATION, 5 => STATIC_VOYAGE,
    6 => HEADER + ADDRESSED + APPLICATION, 7 => ACKNOWLEDGE, 8 => HEADER + APPLICATION, 9 => SAR,
    10 => HEADER + fields(["dest_mmsi", :destination_mmsi]), 11 => BASE_STATION,
    12 => HEADER + fields(
      ["sequence", :sequence_number], ["dest_mmsi", :destination_mmsi], ["retransmit", :retransmit?], ["text"],
    ),
    13 => ACKNOWLEDGE, 14 => HEADER + fields(["text"]), 15 => INTERROGATION, 16 => ASSIGNMENT,
    17 => HEADER + fields(["lon", :longitude], ["lat", :latitude]), 18 => CLASS_B_STANDARD,
    19 => CLASS_B_EXTENDED, 20 => RESERVATIONS, 21 => ATON, 27 => LONG_RANGE,
  }.freeze

  TIME_PARTS = {
    current_time: [["year", :year], ["month", :month], ["day", :day], ["hour", :hour], ["minute", :min],
                   ["second", :sec]],
    eta: [["eta_month", :month], ["eta_day", :day], ["eta_hour", :hour], ["eta_minute", :min]],
  }.freeze
  TIME_READERS = { 4 => :current_time, 11 => :current_time, 5 => :eta }.freeze

  # A message of the reader, with its payload object. `error` is set when the library raised.
  Native = Struct.new(:message, :ais, :type, :error)

  def self.version
    Gem.loaded_specs.fetch(PACKAGE).version.to_s
  end

  def self.check_checksum_mode(checksum)
    raise ArgumentError, "unknown checksum mode #{checksum}" unless CHECKSUM_MODES.include?(checksum)
  end

  # The object that the reader takes as its input. It remembers the number of the line that it gave last, and it
  # continues after that line when the reader is started again.
  class Feed
    attr_reader :number

    def initialize(lines)
      @lines = lines
      @number = 0
    end

    def done?
      @number >= @lines.length
    end

    def each_line
      while @number < @lines.length
        line = @lines[@number]
        @number += 1
        yield line
      end
    end
  end

  # Call `block` with (line number, Native) for each message of an AIS sentence, and for each exception.
  def self.each_message(lines, checksum)
    enforce = checksum == "enforce"
    feed = Feed.new(lines)
    until feed.done?
      reader = NMEAPlus::SourceDecoder.new(feed)
      begin
        reader.each_complete_message do |message|
          next unless message.respond_to?(:ais)

          yield feed.number, open(message, enforce)
        end
      rescue StandardError, SystemStackError => e
        yield feed.number, Native.new(nil, nil, nil, e)
      end
    end
  end

  def self.open(message, enforce)
    if enforce && !message.all_checksums_ok?
      return Native.new(message, nil, nil, ChecksumError.new("the checksum is invalid"))
    end

    ais = message.ais
    Native.new(message, ais, ais.message_type, nil)
  rescue StandardError, SystemStackError => e
    Native.new(message, nil, nil, e)
  end

  def self.unsupported?(native)
    native.ais.instance_of?(NMEAPlus::Message::AIS::VDMPayload::VDMMsgUndefined)
  end

  def self.read(ais, source)
    ais.public_send(source)
  rescue StandardError => e
    raise Records::FieldError.new(source, e)
  end

  # Return the schema fields of a supported message. Types 24 A and B share a class, and the class keeps the
  # readers of earlier messages, so the table comes from the part number and from `auxiliary_craft?`.
  def self.convert(native)
    ais = native.ais
    table = TABLES[native.type]
    if native.type == 24
      table = case read(ais, :part_number)
              when 0 then STATIC_24_A
              when 1 then read(ais, :auxiliary_craft?) ? STATIC_24_B_AUXILIARY : STATIC_24_B_VESSEL
              else STATIC_PART
              end
    end
    raise "the adapter has no field table for type #{native.type}" unless table

    record = {}
    table.each do |name, source, transform|
      value = read(ais, source)
      record[name] = transform ? transform.call(value) : value
    end
    reader = TIME_READERS[native.type]
    if reader
      time = read(ais, reader)
      TIME_PARTS[reader].each { |name, part| record[name] = time&.public_send(part) }
    end
    record
  end

  # The record of one message.
  def self.record(line, native)
    return Records.error(line, native.error, PACKAGE) if native.error
    if native.type.nil? || native.type.zero?
      return { "line" => line, "error" => "no message type", "error_module" => PACKAGE }
    end
    return { "line" => line, "message_type" => native.type, "unsupported" => true } if unsupported?(native)

    { "line" => line, **convert(native) }
  rescue Records::FieldError => e
    Records.error(line, e, PACKAGE)
  rescue StandardError => e
    { "line" => line, "adapter_error" => Records.shorten("#{e.class.name}: #{e.message}") }
  end

  # True for a message that the library decoded: it has no error and its type is supported.
  def self.decoded?(native)
    !native.error && !native.type.nil? && !native.type.zero? && !unsupported?(native)
  end
end
