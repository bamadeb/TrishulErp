import { displayTextCase } from './display-text-case';

describe('displayTextCase', () => {
  it('recases all-caps names', () => {
    expect(displayTextCase('SATYAJIT TUNG (10)')).toBe('Satyajit Tung (10)');
    expect(displayTextCase('SERVICE USER DEMO (7)')).toBe('Service User Demo (7)');
    expect(displayTextCase("A K O'BRIEN")).toBe("A K O'Brien");
  });

  it('leaves mixed-case text alone', () => {
    expect(displayTextCase('Parsuram Samal (15)')).toBe('Parsuram Samal (15)');
    expect(displayTextCase('Head Office HQ')).toBe('Head Office HQ');
  });

  it('keeps codes and short forms in capitals', () => {
    expect(displayTextCase('BHADRAK/SC/00014')).toBe('BHADRAK/SC/00014');
    expect(displayTextCase('GST')).toBe('GST');
    expect(displayTextCase('HQ MAIN GATE')).toBe('HQ Main Gate');
  });
});
