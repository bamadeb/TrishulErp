import { DatePipe, DecimalPipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { MatButton } from '@angular/material/button';
import {
  MAT_DIALOG_DATA,
  MatDialogActions,
  MatDialogClose,
  MatDialogContent,
  MatDialogTitle,
} from '@angular/material/dialog';
import { SerialDetail } from '@trishul/core-api';

/** Every stock movement one serial number made. */
@Component({
  selector: 'trishul-serial-history-dialog',
  imports: [
    DatePipe,
    DecimalPipe,
    MatButton,
    MatDialogTitle,
    MatDialogContent,
    MatDialogActions,
    MatDialogClose,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../data-access/src/lib/inventory.scss',
  template: `
    <h2 mat-dialog-title>{{ serial.serialNo }} · {{ serial.itemCode }}</h2>
    <mat-dialog-content>
      <div class="table-wrap">
        <table class="plain">
          <thead>
            <tr>
              <th>When</th>
              <th>Movement</th>
              <th class="num">Qty</th>
              <th>Location</th>
              <th>Document</th>
              <th>By</th>
            </tr>
          </thead>
          <tbody>
            @for (m of serial.movements; track $index) {
              <tr>
                <td>{{ m.moveAt | date: 'dd MMM yyyy HH:mm' }}</td>
                <td>{{ m.movement }}</td>
                <td class="num">{{ m.quantity | number: '1.0-3' }}</td>
                <td>
                  {{ m.locationName }}{{ m.binCode ? ' · ' + m.binCode : '' }}
                </td>
                <td>{{ m.reference ?? m.documentType }}</td>
                <td>{{ m.performedBy ?? '' }}</td>
              </tr>
            } @empty {
              <tr>
                <td colspan="6" class="empty">No movements recorded.</td>
              </tr>
            }
          </tbody>
        </table>
      </div>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close type="button">Close</button>
    </mat-dialog-actions>
  `,
})
export class SerialHistoryDialog {
  protected readonly serial = inject<SerialDetail>(MAT_DIALOG_DATA);
}
