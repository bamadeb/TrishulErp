import {
  ChangeDetectionStrategy,
  Component,
  inject,
  signal,
} from '@angular/core';
import { FormControl, ReactiveFormsModule } from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { MatCheckboxModule } from '@angular/material/checkbox';
import {
  MAT_DIALOG_DATA,
  MatDialog,
  MatDialogModule,
  MatDialogRef,
} from '@angular/material/dialog';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatIconModule } from '@angular/material/icon';
import { MatSelectModule } from '@angular/material/select';
import {
  ApiClient,
  CustomerSiteOut,
  ServiceCallSiteResult,
  listServiceCallSites,
  setServiceCallSite,
} from '@trishul/core-api';
import { openCustomerSiteDialog } from '@trishul/shared-data-access';
import { EMPTY, catchError, finalize, of } from 'rxjs';

export interface CallSiteData {
  callId: number;
  callNo: string;
  customerId: number;
  customerName: string;
  currentSiteId: number | null;
  hasMachine: boolean;
}

/** Set the site a call is for (pick one of the customer's or add one), and place the machine there. */
@Component({
  selector: 'trishul-call-site-dialog',
  imports: [
    ReactiveFormsModule,
    MatDialogModule,
    MatFormFieldModule,
    MatSelectModule,
    MatCheckboxModule,
    MatButtonModule,
    MatIconModule,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>Site for call {{ data.callNo }}</h2>
    <mat-dialog-content>
      <p class="sub">{{ data.customerName }}</p>
      <mat-form-field appearance="outline" class="full">
        <mat-label>Site</mat-label>
        <mat-icon matPrefix>location_on</mat-icon>
        <mat-select [formControl]="site">
          @for (s of sites() ?? []; track s.id) {
            <mat-option [value]="s.id">
              {{ s.siteName }} · {{ s.siteType }} — {{ s.address }}
            </mat-option>
          }
        </mat-select>
        <mat-hint>
          @if (sites() === null) {
            Loading the customer's sites…
          } @else if (sites()!.length === 0) {
            This customer has no sites yet: add one.
          }
        </mat-hint>
      </mat-form-field>
      <button mat-stroked-button type="button" (click)="addSite()">
        <mat-icon>add_location_alt</mat-icon>New site for this customer
      </button>
      @if (data.hasMachine) {
        <mat-checkbox class="move" [formControl]="moveMachine">
          The machine is working here now (kept in its site history)
        </mat-checkbox>
      }
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close type="button">Cancel</button>
      <button
        mat-flat-button
        type="button"
        [disabled]="
          saving() || site.value === null || site.value === data.currentSiteId
        "
        (click)="save()"
      >
        Save
      </button>
    </mat-dialog-actions>
  `,
  styles: `
    .sub {
      margin: 0 0 1rem;
      color: var(--mat-sys-on-surface-variant);
    }
    .full {
      display: block;
      width: 30rem;
      max-width: 100%;
    }
    .move {
      display: block;
      margin-top: 1rem;
    }
  `,
})
export class CallSiteDialog {
  protected readonly data = inject<CallSiteData>(MAT_DIALOG_DATA);
  private readonly ref = inject(
    MatDialogRef<CallSiteDialog, ServiceCallSiteResult>,
  );
  private readonly api = inject(ApiClient);
  private readonly dialog = inject(MatDialog);

  protected readonly sites = signal<CustomerSiteOut[] | null>(null);
  protected readonly saving = signal(false);
  protected readonly site = new FormControl<number | null>(
    this.data.currentSiteId,
  );
  protected readonly moveMachine = new FormControl(true, { nonNullable: true });

  constructor() {
    this.api
      .call(listServiceCallSites, { callId: this.data.callId })
      .pipe(catchError(() => of([] as CustomerSiteOut[])))
      .subscribe((rows) => this.sites.set(rows));
  }

  protected addSite(): void {
    openCustomerSiteDialog(this.dialog, {
      customerId: this.data.customerId,
      customerName: this.data.customerName,
    }).subscribe((site) => {
      if (!site) return;
      this.sites.update((list) => [...(list ?? []), site]);
      this.site.setValue(site.id);
    });
  }

  protected save(): void {
    const siteId = this.site.value;
    if (siteId === null || this.saving()) return;
    this.saving.set(true);
    this.api
      .call(setServiceCallSite, {
        callId: this.data.callId,
        body: {
          customerSiteId: siteId,
          moveMachine: this.data.hasMachine && this.moveMachine.value,
        },
      })
      .pipe(
        finalize(() => this.saving.set(false)),
        catchError(() => EMPTY), // the error toast has been shown
      )
      .subscribe((result) => this.ref.close(result));
  }
}
