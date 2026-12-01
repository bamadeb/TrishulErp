import { AccountGroupItem, LedgerItem } from '@trishul/core-api';

export type LedgerType = LedgerItem['accountType'];
export type ClassType = AccountGroupItem['classType'];

export const CLASS_ORDER: { type: ClassType; label: string }[] = [
  { type: 'Asset', label: 'Assets' },
  { type: 'Liability', label: 'Liabilities' },
  { type: 'Equity', label: 'Equity' },
  { type: 'Income', label: 'Income' },
  { type: 'Expense', label: 'Expenses' },
];

export const LEDGER_TYPES: LedgerType[] = [
  'General',
  'Bank',
  'Cash',
  'Receivable',
  'Payable',
  'Tax',
  'Stock',
  'Income',
  'Expense',
];

/** Same rule as the backend (modules/acc/coa_service.py): which classes each ledger type may sit in. */
export const TYPE_CLASSES: Record<LedgerType, ClassType[]> = {
  General: ['Asset', 'Liability', 'Equity', 'Income', 'Expense'],
  Bank: ['Asset', 'Liability'],
  Cash: ['Asset'],
  Receivable: ['Asset'],
  Stock: ['Asset'],
  Payable: ['Liability'],
  Tax: ['Asset', 'Liability'],
  Income: ['Income'],
  Expense: ['Expense'],
};

/** A group as a pick-list entry: indented under its parent. */
export interface GroupOption {
  id: number;
  label: string;
  depth: number;
  group: AccountGroupItem;
}

/** Groups in chart order (class, then tree), each with its depth. */
export function groupTree(groups: AccountGroupItem[]): GroupOption[] {
  const children = new Map<number | null, AccountGroupItem[]>();
  for (const g of groups) {
    const list = children.get(g.parentGroupId) ?? [];
    list.push(g);
    children.set(g.parentGroupId, list);
  }
  const known = new Set(groups.map((g) => g.id));
  const out: GroupOption[] = [];
  const walk = (g: AccountGroupItem, depth: number): void => {
    out.push({
      id: g.id,
      label: `${'  '.repeat(depth)}${g.name}`,
      depth,
      group: g,
    });
    for (const child of sortGroups(children.get(g.id) ?? [])) {
      walk(child, depth + 1);
    }
  };
  for (const cls of CLASS_ORDER) {
    const roots = groups.filter(
      (g) =>
        g.classType === cls.type &&
        (g.parentGroupId === null || !known.has(g.parentGroupId)),
    );
    for (const root of sortGroups(roots)) {
      walk(root, 0);
    }
  }
  return out;
}

function sortGroups(list: AccountGroupItem[]): AccountGroupItem[] {
  return [...list].sort(
    (a, b) => a.sortOrder - b.sortOrder || a.name.localeCompare(b.name),
  );
}
