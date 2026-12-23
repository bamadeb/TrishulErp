import { FormControl } from '@angular/forms';
import { TrishulValidators } from './validators';

describe('TrishulValidators', () => {
  const check = (validator: keyof typeof TrishulValidators, value: string) =>
    TrishulValidators[validator](new FormControl(value));

  it('accepts valid Indian identifiers', () => {
    expect(check('gstin', '27AAPFU0939F1ZV')).toBeNull();
    expect(check('pan', 'aapfu0939f')).toBeNull();
    expect(check('aadhaar', '234567890123')).toBeNull();
    expect(check('aadhaar', '2345 6789 0123')).toBeNull();
    expect(check('pincode', '411001')).toBeNull();
    expect(check('mobile', '+919876543210')).toBeNull();
  });

  it('rejects malformed values', () => {
    expect(check('gstin', '27AAPFU0939F1V')).toEqual({ gstin: true });
    expect(check('pan', 'ABCDE1234')).toEqual({ pan: true });
    expect(check('aadhaar', '23456789012')).toEqual({ aadhaar: true });
    expect(check('aadhaar', '2345678901234')).toEqual({ aadhaar: true });
    expect(check('pincode', '011001')).toEqual({ pincode: true });
    expect(check('mobile', '5876543210')).toEqual({ mobile: true });
  });

  it('leaves empty values to Validators.required', () => {
    expect(check('pan', '')).toBeNull();
    expect(check('aadhaar', '')).toBeNull();
  });
});
