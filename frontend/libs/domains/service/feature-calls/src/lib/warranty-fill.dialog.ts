import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  inject,
  signal,
} from '@angular/core';
import { MatButtonModule } from '@angular/material/button';
import { MatDialogModule, MatDialogRef } from '@angular/material/dialog';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MachineApi, WarrantyFill } from '@trishul/service-data-access';
import { EMPTY, catchError, finalize } from 'rxjs';

/** Preview of the warranty dates worked out from the models, then "Save". Closes with what was saved. */
@Component({
  selector: 'trishul-warranty-fill-dialog',
  imports: [DatePipe, MatDialogModule, MatButtonModule, MatProgressBar],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>Fill warranties from the models</h2>
    <mat-dialog-content>
      @if (busy()) {
        <mat-progress-bar mode="indeterminate" />
      }
      @if (plan(); as p) {
        <p>
          The warranty starts on the commissioning date, or the sale date if
          there is none, and lasts as long as the model says. Nothing is saved
          yet.
        </p>
        <dl>
          <div>
            <dt>Will be filled</dt>
            <dd>{{ p.machines }}</dd>
          </div>
          <div>
            <dt>Dates already entered (kept)</dt>
            <dd>{{ p.alreadySet }}</dd>
          </div>
          <div>
            <dt>Warranty already over</dt>
            <dd>{{ p.over }}</dd>
          </div>
          <div>
            <dt>No commissioning or sale date</dt>
            <dd>{{ p.noStart }}</dd>
          </div>
          <div>
            <dt>Model has no standard warranty</dt>
            <dd>{{ p.modelNotSet }}</dd>
          </div>
        </dl>

        @if (p.models.length) {
          <h3>By model</h3>
          <div class="scroll">
            <table>
              <thead>
                <tr>
                  <th>Model</th>
                  <th>Warranty</th>
                  <th>Machines</th>
                  <th>Services</th>
                </tr>
              </thead>
              <tbody>
                @for (m of p.models; track m.modelId) {
                  <tr>
                    <td>
                      <b>{{ m.modelCode }}</b>
                    </td>
                    <td>
                      {{ m.months }} months
                      @if (m.hours) {
                        or {{ m.hours }} h
                      }
                    </td>
                    <td>{{ m.machines }}</td>
                    <td>
                      @if (m.services) {
                        {{ m.services }}
                      } @else {
                        <span class="warn">None, so no visits planned</span>
                      }
                    </td>
                  </tr>
                }
              </tbody>
            </table>
          </div>
          <h3>
            Machines
            @if (p.machines > p.shown.length) {
              (first {{ p.shown.length }} of {{ p.machines }})
            }
          </h3>
          <div class="scroll">
            <table>
              <thead>
                <tr>
                  <th>Machine</th>
                  <th>From</th>
                  <th>Till</th>
                  <th>Hours</th>
                </tr>
              </thead>
              <tbody>
                @for (m of p.shown; track m.machineId) {
                  <tr>
                    <td>
                      {{ m.serialNumber }} · {{ m.modelCode }}
                      <div class="muted">{{ m.customerName }}</div>
                    </td>
                    <td>{{ m.warrantyStartDate | date: 'dd MMM yyyy' }}</td>
                    <td>{{ m.warrantyEndDate | date: 'dd MMM yyyy' }}</td>
                    <td>{{ m.warrantyHoursLimit ?? '—' }}</td>
                  </tr>
                }
              </tbody>
            </table>
          </div>
        } @else {
          <p>
            No machine can be filled.
            @if (p.modelNotSet) {
              Edit a model to enter its standard warranty first.
            }
          </p>
        }
      } @else if (failed()) {
        <p>Could not work out the warranties. Close this and try again.</p>
      } @else {
        <p>Working out the warranties…</p>
      }
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button mat-dialog-close type="button">Close</button>
      <button
        mat-flat-button
        type="button"
        [disabled]="busy() || !plan()?.machines"
        (click)="save()"
      >
        Save warranties
      </button>
    </mat-dialog-actions>
  `,
  styles: `
    dl {
      display: flex;
      flex-wrap: wrap;
      gap: 0.5rem 2rem;
      margin: 0 0 1rem;
    }
    dt,
    .muted {
      color: var(--mat-sys-on-surface-variant);
      font: var(--mat-sys-body-small);
    }
    dd {
      margin: 0;
      font: var(--mat-sys-headline-small);
    }
    h3 {
      margin: 1rem 0 0.5rem;
      font: var(--mat-sys-title-small);
    }
    .warn {
      color: var(--mat-sys-error);
    }
    .scroll {
      max-height: 16rem;
      overflow: auto;
    }
    table {
      width: 100%;
      border-collapse: collapse;
    }
    th,
    td {
      padding: 0.4rem 0.75rem 0.4rem 0;
      text-align: left;
      vertical-align: top;
      border-bottom: 1px solid var(--mat-sys-outline-variant);
    }
  `,
})
export class WarrantyFillDialog {
  private readonly api = inject(MachineApi);
  private readonly ref =
    inject<MatDialogRef<WarrantyFillDialog, WarrantyFill>>(MatDialogRef);
  protected readonly plan = signal<WarrantyFill | null>(null);
  protected readonly busy = signal(true);
  protected readonly failed = signal(false);

  constructor() {
    this.api
      .warrantyPreview()
      .pipe(
        finalize(() => this.busy.set(false)),
        catchError(() => {
          this.failed.set(true);
          return EMPTY;
        }),
      )
      .subscribe((plan) => this.plan.set(plan));
  }

  protected save(): void {
    if (this.busy()) return;
    this.busy.set(true);
    this.api
      .fillWarranties()
      .pipe(
        finalize(() => this.busy.set(false)),
        catchError(() => EMPTY), // the error toast has been shown
      )
      .subscribe((saved) => this.ref.close(saved));
  }
}
