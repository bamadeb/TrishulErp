import { addMonths } from './company-document-form.dialog';

describe('addMonths', () => {
  it('runs a validity period to the day before the same date', () => {
    expect(addMonths('2026-04-01', 12)).toBe('2027-03-31');
    expect(addMonths('2026-12-24', 11)).toBe('2027-11-23');
  });

  it('copes with month ends and leap years', () => {
    expect(addMonths('2026-01-31', 1)).toBe('2026-03-02'); // 31 Feb rolls into March, less a day
    expect(addMonths('2028-02-29', 12)).toBe('2029-02-28');
  });
});
