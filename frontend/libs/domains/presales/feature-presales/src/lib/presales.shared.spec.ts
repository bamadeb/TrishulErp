import { isoToLocal, localToIso } from './presales.shared';

describe('presales date helpers', () => {
  it('turns a datetime-local value into a UTC timestamp and back', () => {
    const iso = localToIso('2026-12-04T10:30');
    expect(iso).toMatch(/^2026-12-04T|^2026-12-03T/);
    expect(isoToLocal(iso)).toBe('2026-12-04T10:30');
  });

  it('treats an empty value as nothing', () => {
    expect(localToIso('')).toBeNull();
    expect(localToIso(null)).toBeNull();
    expect(isoToLocal(null)).toBe('');
  });
});
