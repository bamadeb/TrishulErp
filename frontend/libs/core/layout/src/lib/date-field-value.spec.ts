import { dateOf, fieldValue, lastDayOf, timeOf } from './date-field-value';

describe('date field values', () => {
  it('reads each kind of value as a local day', () => {
    expect(dateOf('2026-12-30')).toEqual(new Date(2026, 11, 30));
    expect(dateOf('2026-12')).toEqual(new Date(2026, 11, 1));
    expect(dateOf('2026-12-30T10:30')).toEqual(new Date(2026, 11, 30));
    expect(dateOf('')).toBeNull();
  });

  it('writes the value the field expects', () => {
    const day = new Date(2027, 0, 5);
    expect(fieldValue('date', day)).toBe('2027-01-05');
    expect(fieldValue('month', day)).toBe('2027-01');
    expect(fieldValue('datetime-local', day, '09:05')).toBe('2027-01-05T09:05');
  });

  it('keeps the time of a date-and-time value', () => {
    expect(timeOf('2026-12-30T10:30')).toBe('10:30');
    expect(timeOf('')).toMatch(/^\d{2}:\d{2}$/);
  });

  it('lets a month field use the whole of its last month', () => {
    expect(lastDayOf('2027-02')).toEqual(new Date(2027, 1, 28));
    expect(lastDayOf('2027-02-10')).toEqual(new Date(2027, 1, 10));
  });
});
