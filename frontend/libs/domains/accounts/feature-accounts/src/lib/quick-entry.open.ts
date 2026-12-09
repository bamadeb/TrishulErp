import { MatDialog } from '@angular/material/dialog';
import {
  ApiClient,
  VoucherDetail,
  getJournalVoucherOptions,
  getVoucherOptions,
  getVoucherTemplate,
} from '@trishul/core-api';
import { Observable, switchMap } from 'rxjs';
import { JournalFormDialog } from './journal-form.dialog';
import { VoucherFormDialog } from './voucher-form.dialog';

/** Open the voucher or journal form filled in from a quick entry; resolves with the saved voucher, if any. */
export function useQuickEntry(
  dialog: MatDialog,
  api: ApiClient,
  companyId: number,
  templateId: number,
): Observable<VoucherDetail | undefined> {
  return api
    .call(getVoucherTemplate, { templateId })
    .pipe(
      switchMap((template) =>
        template.voucherType === 'Journal'
          ? api
              .call(getJournalVoucherOptions, { companyId })
              .pipe(
                switchMap((options) =>
                  dialog
                    .open<JournalFormDialog, unknown, VoucherDetail>(
                      JournalFormDialog,
                      {
                        data: { companyId, options, template },
                        maxWidth: '95vw',
                      },
                    )
                    .afterClosed(),
                ),
              )
          : api
              .call(getVoucherOptions, { companyId })
              .pipe(
                switchMap((options) =>
                  dialog
                    .open<VoucherFormDialog, unknown, VoucherDetail>(
                      VoucherFormDialog,
                      {
                        data: { companyId, options, template },
                        maxWidth: '95vw',
                      },
                    )
                    .afterClosed(),
                ),
              ),
      ),
    );
}
