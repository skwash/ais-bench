# Records in the JSONL format of `ais-bench decode`: one object per message.
require "json"

module Records
  MESSAGE_LIMIT = 200
  # Exceptions that Ruby itself raises when code meets a value it did not expect. The scorer reports them as
  # internal errors (`error_module` "builtins"). Any other error is the library's own.
  BUILTIN_ERRORS = [
    ArgumentError, EncodingError, FloatDomainError, IndexError, NameError, RangeError, RegexpError,
    SystemStackError, TypeError, ZeroDivisionError,
  ].freeze

  # A getter of a library object raised. `field` is the library method, `cause` is the exception.
  class FieldError < StandardError
    attr_reader :field, :original

    def initialize(field, original)
      super("#{original.message} (reading #{field})")
      @field = field
      @original = original
    end
  end

  def self.shorten(text)
    text.dup.force_encoding(Encoding::ISO_8859_1).encode(Encoding::UTF_8)[0, MESSAGE_LIMIT]
  end

  def self.error(line, exception, package)
    original = exception.is_a?(FieldError) ? exception.original : exception
    builtin = BUILTIN_ERRORS.any? { |kind| original.is_a?(kind) }
    text = "#{original.class.name}: #{exception.message}"
    { "line" => line, "error" => shorten(text), "error_module" => builtin ? "builtins" : package }
  end

  # JSON text with only ASCII characters, as Python's `json.dumps` writes. The scorer reads ASCII.
  def self.to_json_line(value)
    JSON.generate(value, script_safe: false, ascii_only: true)
  end
end
