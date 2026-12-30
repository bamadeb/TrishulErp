/** The kinds of <input> that get the calendar. Time-only fields have no date to pick. */
export type DateFieldKind = 'date' | 'month' | 'datetime-local';

export function isDateFieldKind(type: string): type is DateFieldKind {
  return type === 'date' || type === 'month' || type === 'datetime-local';
}

/** The day of a field value (the first of the month for a month field), in the user's own time zone. */
export function dateOf(value: string): Date | null {
  const match = /^(\d{4})-(\d{2})(?:-(\d{2}))?/.exec(value);
  return match
    ? new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3] ?? 1))
    : null;
}

/** The last day a `max` allows: a month field's max covers that whole month. */
export function lastDayOf(max: string): Date | null {
  const date = dateOf(max);
  return date && /^\d{4}-\d{2}$/.test(max)
    ? new Date(date.getFullYear(), date.getMonth() + 1, 0)
    : date;
}

/** The hh:mm of a date-and-time value, or the time now when it has none yet. */
export function timeOf(value: string): string {
  const match = /T(\d{2}:\d{2})/.exec(value);
  if (match) return match[1];
  const now = new Date();
  return `${two(now.getHours())}:${two(now.getMinutes())}`;
}

/** What the field holds for a picked day: 2026-12-30, 2026-12 or 2026-12-30T10:30. */
export function fieldValue(
  kind: DateFieldKind,
  date: Date,
  time = timeOf(''),
): string {
  const year = String(date.getFullYear()).padStart(4, '0');
  const month = `${year}-${two(date.getMonth() + 1)}`;
  if (kind === 'month') return month;
  const day = `${month}-${two(date.getDate())}`;
  return kind === 'date' ? day : `${day}T${time}`;
}

function two(n: number): string {
  return String(n).padStart(2, '0');
}
