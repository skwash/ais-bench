// What a library returned for one input line.
export const MESSAGE = 0;
export const PENDING = 1; // Part of a multipart message. The message is not complete yet.
export const UNSUPPORTED = 2; // A valid message of a type that the library does not decode.
export const ERROR = 3;

// A getter of a library result threw. `field` is the library field, `cause` is the exception.
export class FieldError extends Error {
  constructor(field, cause) {
    super(`${cause?.message ?? cause} (reading ${field})`);
    this.name = cause?.name ?? "Error";
    this.cause = cause;
  }
}
