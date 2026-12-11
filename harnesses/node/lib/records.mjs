// Records in the JSONL format of `ais-bench decode`: one object per line of input.
import { ERROR, FieldError, MESSAGE, PENDING, UNSUPPORTED } from "./outcome.mjs";

const MESSAGE_LIMIT = 200;
const BUILTIN_ERRORS = new Set(["TypeError", "RangeError", "ReferenceError", "SyntaxError", "EvalError", "URIError"]);

// `error_module` is "builtins" for an exception that the JavaScript runtime defines, such as TypeError.
// The scorer reports it as an internal error. Any other error is the library's own.
function errorRecord(line, name, text, packageName) {
  const module = BUILTIN_ERRORS.has(name) ? "builtins" : packageName;
  const shown = `${name}: ${text}`.slice(0, MESSAGE_LIMIT);
  return { line, error: shown, error_module: module };
}

// Return the record for the result of one line, or null when the line completes no message.
export function recordFor(line, native, decoder, packageName) {
  switch (decoder.outcome(native)) {
    case PENDING:
      return null;
    case UNSUPPORTED:
      return { line, message_type: decoder.unsupportedType(native), unsupported: true };
    case ERROR: {
      const { text, name } = decoder.failure(native);
      return errorRecord(line, name, text, packageName);
    }
    case MESSAGE:
      try {
        return { line, ...decoder.convert(native) };
      } catch (error) {
        if (error instanceof FieldError) return errorRecord(line, error.name, error.message, packageName);
        return { line, adapter_error: `${error?.name}: ${error?.message}`.slice(0, MESSAGE_LIMIT) };
      }
    default:
      throw new Error("unknown outcome");
  }
}

// The call to `parse` can throw. That is an error of the library, not of the adapter.
export function parseRecord(line, text, decoder, packageName) {
  let native;
  try {
    native = decoder.parse(text);
  } catch (error) {
    return errorRecord(line, error?.name ?? "Error", error?.message ?? String(error), packageName);
  }
  return recordFor(line, native, decoder, packageName);
}

// JSON text with only ASCII characters, as Python's `json.dumps` writes. The scorer reads ASCII.
// NaN becomes null, which is how a library says that a number is not available.
export function toAsciiJson(value) {
  return JSON.stringify(value).replace(/[\u007f-￿]/g, (c) => `\\u${c.charCodeAt(0).toString(16).padStart(4, "0")}`);
}
