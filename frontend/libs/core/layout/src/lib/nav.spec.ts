import { isHiddenForRoles } from './nav';

describe('isHiddenForRoles', () => {
  const item = { label: 'Inventory', hiddenForRoles: ['Service Team Lead'] };

  it('hides the entry from a user with only the listed role', () => {
    expect(isHiddenForRoles(item, ['Service Team Lead'])).toBe(true);
  });

  it('keeps it for other roles, and for a user who also holds one', () => {
    expect(isHiddenForRoles(item, ['Warehouse / stores'])).toBe(false);
    expect(isHiddenForRoles(item, ['Service Team Lead', 'Warehouse / stores'])).toBe(false);
    expect(isHiddenForRoles(item, [])).toBe(false);
  });

  it('leaves entries without the rule alone', () => {
    expect(isHiddenForRoles({ label: 'Service' }, ['Service Team Lead'])).toBe(false);
  });
});
