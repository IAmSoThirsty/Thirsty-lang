"""Portable UTC calendar operations emitted into governed Node programs."""

from utf.thirsty_lang.time_tools import (
    MAX_INSTANT,
    MIN_INSTANT,
    US_PER_DAY,
    US_PER_SECOND,
)

TIME_RUNTIME = (
    f"const __minInstant = {MIN_INSTANT}n, __maxInstant = {MAX_INSTANT}n;\n"
    f"const __microsPerDay = {US_PER_DAY}n, __microsPerSecond = {US_PER_SECOND}n;\n"
    + r"""
function __calendarDate(text) {
  if (typeof text !== 'string' || text.length !== 10 || !/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(text)) {
    throw new TypeError('Expected a Gregorian date in YYYY-MM-DD form');
  }
  const [year, month, day] = text.split('-').map(Number);
  const date = new Date(0);
  date.setUTCFullYear(year, month - 1, day);
  if (!year || date.getUTCFullYear() !== year || date.getUTCMonth() + 1 !== month ||
      date.getUTCDate() !== day) throw new RangeError('Invalid Gregorian date');
  return date;
}
function __timeInteger(value) {
  if (typeof value !== 'bigint') throw new TypeError('Expected an Int time argument');
  return value;
}
function __checkInstant(value) {
  value = __timeInteger(value);
  if (value < __minInstant || value > __maxInstant) {
    throw new RangeError('UTC instant is outside years 0001 through 9999');
  }
  return value;
}
function __parseInstant(text) {
  if (typeof text !== 'string' || text.length > 32) {
    throw new TypeError('Expected a bounded UTC or fixed-offset timestamp');
  }
  const match = /^([0-9]{4}-[0-9]{2}-[0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})(?:\.([0-9]{1,6}))?(Z|[+-][0-9]{2}:[0-9]{2})$/.exec(text);
  if (!match || match[0].length !== text.length) throw new RangeError('Expected a UTC or fixed-offset timestamp');
  const [, day, hour, minute, second, fraction = '', zone] = match;
  const hours = Number(hour), minutes = Number(minute), seconds = Number(second);
  if (hours >= 24 || minutes >= 60 || seconds >= 60) {
    throw new RangeError('Invalid timestamp time of day');
  }
  let offset = 0;
  if (zone !== 'Z') {
    const h = Number(zone.slice(1, 3)), m = Number(zone.slice(4, 6));
    if (h >= 24 || m >= 60) throw new RangeError('Invalid timestamp offset');
    offset = (60 * h + m) * 60 * (zone[0] === '-' ? -1 : 1);
  }
  const elapsed = hours * 3600 + minutes * 60 + seconds - offset;
  return __checkInstant(
    BigInt(__calendarDate(day).getTime()) * 1000n + BigInt(elapsed) * __microsPerSecond +
      BigInt(fraction.padEnd(6, '0'))
  );
}
function __formatInstant(micros) {
  const total = __checkInstant(micros);
  const fraction = ((total % __microsPerSecond) + __microsPerSecond) % __microsPerSecond;
  const milliseconds = (total - fraction) / 1000n;
  const date = new Date(Number(milliseconds));
  return date.toISOString().slice(0, 19) + '.' + String(fraction).padStart(6, '0') + 'Z';
}
function __utcDate(micros) {
  return __formatInstant(micros).slice(0, 10);
}
function __calendarAddMonths(text, count) {
  const date = __calendarDate(text);
  const index = BigInt(12 * (date.getUTCFullYear() - 1) + date.getUTCMonth()) + __timeInteger(count);
  if (index < 0n || index >= 9999n * 12n) {
    throw new RangeError('Gregorian month is outside years 0001 through 9999');
  }
  const year = Number(index / 12n) + 1, month = Number(index % 12n);
  const last = new Date(0);
  last.setUTCFullYear(year, month + 1, 0);
  const day = Math.min(date.getUTCDate(), last.getUTCDate());
  date.setUTCFullYear(year, month, day);
  return date.toISOString().slice(0, 10);
}
function __timeModule() {
  return new Map([
    ['add_days', __stdlibFunction((text, count) =>
      __utcDate(BigInt(__calendarDate(text).getTime()) * 1000n + __timeInteger(count) * __microsPerDay), 2)],
    ['add_months', __stdlibFunction(__calendarAddMonths, 2)],
    ['days_between', __stdlibFunction((first, last) =>
      BigInt(__calendarDate(last).getTime() - __calendarDate(first).getTime()) * 1000n / __microsPerDay, 2)],
    ['weekday', __stdlibFunction(text => BigInt(__calendarDate(text).getUTCDay() || 7), 1)],
    ['parse_instant', __stdlibFunction(__parseInstant, 1)],
    ['format_instant', __stdlibFunction(__formatInstant, 1)],
    ['utc_date', __stdlibFunction(__utcDate, 1)],
    ['now', __stdlibFunction(() => __readInput('clock-now', {}), 0)],
    ['epoch_ms', __stdlibFunction(() => __readInput('clock-epoch-ms', {}), 0)],
  ]);
}
"""
)
