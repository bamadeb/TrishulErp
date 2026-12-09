import { MatDialog } from '@angular/material/dialog';
import {
  ApiClient,
  VoucherTemplateDetail,
  VoucherTemplateUpdate,
  createVoucherTemplate,
  updateVoucherTemplate,
  withRowVersion,
} from '@trishul/core-api';
import { Observable, of, switchMap } from 'rxjs';
import {
  QuickEntryName,
  QuickEntryNameData,
  QuickEntryNameDialog,
} from './quick-entry-name.dialog';

const MONTHS = [
  'Jan',
  'Feb',
  'Mar',
  'Apr',
  'May',
  'Jun',
  'Jul',
  'Aug',
  'Sep',
  'Oct',
  'Nov',
  'Dec',
];

/** A quick entry's narration for a voucher date: {month} → "Dec 2026", {date} → "09 Dec 2026". */
export function fillNarration(
  text: string | null | undefined,
  date: string,
): string {
  if (!text) {
    return '';
  }
  const [y, m, d] = (date || '').split('-').map(Number);
  if (!y || !m) {
    return text;
  }
  const month = `${MONTHS[m - 1]} ${y}`;
  return text
    .replace(/\{month\}/gi, month)
    .replace(/\{date\}/gi, `${String(d).padStart(2, '0')} ${month}`);
}

/** The quick entry a form was opened from (to offer "update" instead of "save as new"). */
export interface QuickEntryRef {
  id: number;
  name: string;
  rowVersion: string;
}

/**
 * Ask for the quick entry's name, then save it: a new one, or (opened from a quick entry and "Replace" ticked)
 * an update of that one. Resolves with the saved quick entry, or undefined if cancelled.
 */
export function saveQuickEntry(
  dialog: MatDialog,
  api: ApiClient,
  companyId: number,
  from: QuickEntryRef | null,
  body: Omit<VoucherTemplateUpdate, 'name'>,
): Observable<VoucherTemplateDetail | undefined> {
  return askQuickEntryName(dialog, from?.name ?? '', from?.name).pipe(
    switchMap((answer) => {
      if (!answer) {
        return of(undefined);
      }
      const full = { ...body, name: answer.name };
      return from && answer.replace
        ? api.call(
            updateVoucherTemplate,
            { templateId: from.id, body: full },
            withRowVersion(from.rowVersion),
          )
        : api.call(createVoucherTemplate, { body: { ...full, companyId } });
    }),
  );
}

/** Asks for a quick entry's name; resolves with it (and "replace"), or undefined if cancelled. */
export function askQuickEntryName(
  dialog: MatDialog,
  name: string,
  replaceName?: string,
  hint = 'e.g. Angul site rent, Electricity HO, Bank charges SBI',
): Observable<QuickEntryName | undefined> {
  return dialog
    .open<QuickEntryNameDialog, QuickEntryNameData, QuickEntryName>(
      QuickEntryNameDialog,
      { data: { name, hint, replaceName } },
    )
    .afterClosed();
}
