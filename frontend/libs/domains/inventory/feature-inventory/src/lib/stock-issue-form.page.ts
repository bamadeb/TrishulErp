import {
  ChangeDetectionStrategy,
  Component,
  inject,
  signal,
} from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { FormControl, ReactiveFormsModule } from '@angular/forms';
import { MatButton, MatIconButton } from '@angular/material/button';
import {
  MatAutocomplete,
  MatAutocompleteTrigger,
} from '@angular/material/autocomplete';
import { MatFormField, MatHint, MatLabel } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatOption, MatSelect } from '@angular/material/select';
import { Router, RouterLink } from '@angular/router';
import {
  ApiClient,
  IssuePartRequest,
  IssueContext,
  ItemListItem,
  ReservationOwner,
  createStockIssue,
  getIssueContext,
  listItems,
  listReservationOwners,
} from '@trishul/core-api';
import {
  InventoryLookups,
  ItemPicker,
  SerialField,
  isoDate,
  locationLabel,
  n0,
} from '@trishul/inventory-data-access';
import { PageHeader } from '@trishul/shared-ui';
import {
  EMPTY,
  Observable,
  Subject,
  catchError,
  debounceTime,
  finalize,
  forkJoin,
  map,
  of,
  switchMap,
} from 'rxjs';

type IssueType = 'Service' | 'Internal' | 'Sample';

interface Line {
  item: FormControl<ItemListItem | null>;
  quantity: string;
  partRequestId: number | null;
  serialIds: number[];
  remarks: string;
}

/** Issue parts from a location to a service call's engineer, or for internal use / samples. */
@Component({
  selector: 'trishul-stock-issue-form-page',
  imports: [
    ReactiveFormsModule,
    RouterLink,
    MatButton,
    MatIconButton,
    MatAutocomplete,
    MatAutocompleteTrigger,
    MatFormField,
    MatHint,
    MatLabel,
    MatIcon,
    MatInput,
    MatSelect,
    MatOption,
    ItemPicker,
    SerialField,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../data-access/src/lib/inventory.scss',
  styles: `
    .grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(14rem, 1fr));
      gap: 0.75rem;
      align-items: start;
    }
    .line {
      display: grid;
      grid-template-columns:
        minmax(16rem, 2fr) 7rem minmax(12rem, 1fr) minmax(12rem, 1fr)
        auto;
      gap: 0.5rem;
      align-items: start;
      padding: 0.5rem 0;
      border-bottom: 1px solid var(--mat-sys-outline-variant);
    }
    .requests {
      display: flex;
      flex-wrap: wrap;
      gap: 0.5rem;
      margin: 0.5rem 0;
    }
  `,
  template: `
    <trishul-page-header
      title="Issue parts"
      subtitle="The stock leaves the location when you save: oldest GRN batch first, using the call's reservation"
    >
      <a mat-button routerLink="..">Back to issues</a>
    </trishul-page-header>

    <section class="card">
      <div class="grid">
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Type</mat-label>
          <mat-select [value]="issueType()" (valueChange)="setType($event)">
            <mat-option value="Service">Service call</mat-option>
            <mat-option value="Internal">Internal use</mat-option>
            <mat-option value="Sample">Sample</mat-option>
          </mat-select>
        </mat-form-field>
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>From location</mat-label>
          <mat-select
            [value]="locationId()"
            (valueChange)="locationId.set($event)"
          >
            @for (l of locations(); track l.id) {
              <mat-option [value]="l.id">{{ label(l) }}</mat-option>
            }
          </mat-select>
        </mat-form-field>
        @if (issueType() === 'Service') {
          <mat-form-field appearance="outline" subscriptSizing="dynamic">
            <mat-label>Service call</mat-label>
            <input
              matInput
              [value]="callText()"
              (input)="onCallType($any($event.target).value)"
              [matAutocomplete]="calls"
              autocomplete="off"
            />
            <mat-autocomplete
              #calls="matAutocomplete"
              [displayWith]="callNumber"
              (optionSelected)="pickCall($event.option.value)"
            >
              @for (c of callOptions(); track c.id) {
                <mat-option [value]="c"
                  ><strong>{{ c.number }}</strong> · {{ c.customerName }} ·
                  {{ c.status }}</mat-option
                >
              }
            </mat-autocomplete>
            @if (context(); as c) {
              <mat-hint>{{ c.customerName }} · {{ c.callStatus }}</mat-hint>
            }
          </mat-form-field>
          <mat-form-field appearance="outline" subscriptSizing="dynamic">
            <mat-label>Issued to engineer</mat-label>
            <mat-select
              [value]="engineerId()"
              (valueChange)="engineerId.set($event)"
              [disabled]="!context()"
            >
              <mat-option [value]="null">—</mat-option>
              @for (e of context()?.engineers ?? []; track e.employeeId) {
                <mat-option [value]="e.employeeId"
                  >{{ e.name }}{{ e.isLead ? ' (lead)' : '' }}</mat-option
                >
              }
            </mat-select>
          </mat-form-field>
        }
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Date</mat-label>
          <input
            matInput
            type="date"
            [max]="today"
            [value]="issueDate()"
            (input)="issueDate.set($any($event.target).value)"
          />
        </mat-form-field>
        <mat-form-field appearance="outline" subscriptSizing="dynamic">
          <mat-label>Remarks</mat-label>
          <input
            matInput
            maxlength="300"
            [value]="remarks()"
            (input)="remarks.set($any($event.target).value)"
          />
        </mat-form-field>
      </div>
    </section>

    <section class="card">
      <h2>Parts</h2>
      @if (context()?.partRequests?.length) {
        <p class="muted">
          The engineer's open part requests on this call are listed below.
          Remove any you are not issuing; click a request to add it back.
        </p>
        <div class="requests">
          @for (r of context()!.partRequests; track r.id) {
            <button
              mat-stroked-button
              type="button"
              [disabled]="!r.itemId || used(r.id)"
              (click)="addFromRequest(r)"
            >
              <mat-icon>add</mat-icon>{{ r.itemCode ?? r.description }} ×
              {{ r.quantity }} · {{ r.status }}
            </button>
          }
        </div>
      }
      @for (line of lines(); track line; let i = $index) {
        <div class="line">
          <trishul-item-picker [formControl]="line.item" />
          <mat-form-field appearance="outline" subscriptSizing="dynamic">
            <mat-label>Qty</mat-label>
            <input
              matInput
              type="number"
              min="0"
              [value]="line.quantity"
              (input)="patch(i, { quantity: $any($event.target).value })"
            />
          </mat-form-field>
          @if (line.item.value; as picked) {
            @if (picked.isSerialized) {
              <trishul-serial-field
                mode="out"
                [itemId]="picked.id"
                [locationId]="locationId()"
                [units]="n0(line.quantity)"
                [ids]="line.serialIds"
                (idsChange)="patch(i, { serialIds: $event })"
              />
            } @else {
              <span></span>
            }
          } @else {
            <span></span>
          }
          <mat-form-field appearance="outline" subscriptSizing="dynamic">
            <mat-label>Remarks</mat-label>
            <input
              matInput
              maxlength="200"
              [value]="line.remarks"
              (input)="patch(i, { remarks: $any($event.target).value })"
            />
            @if (line.partRequestId) {
              <mat-hint>Part request {{ line.partRequestId }}</mat-hint>
            }
          </mat-form-field>
          <button
            mat-icon-button
            type="button"
            aria-label="Remove line"
            (click)="remove(i)"
          >
            <mat-icon>delete</mat-icon>
          </button>
        </div>
      }
      <p>
        <button mat-button type="button" (click)="add()">
          <mat-icon>add</mat-icon>Add line
        </button>
      </p>
      <button
        mat-flat-button
        type="button"
        [disabled]="!canSave() || busy()"
        (click)="save()"
      >
        <mat-icon>outbox</mat-icon>Issue
      </button>
    </section>
  `,
})
export class StockIssueFormPage {
  private readonly api = inject(ApiClient);
  private readonly router = inject(Router);
  private readonly lookups = inject(InventoryLookups);
  protected readonly label = locationLabel;
  protected readonly n0 = n0;
  protected readonly today = isoDate(new Date());
  protected readonly locations = toSignal(this.lookups.locations(), {
    initialValue: [],
  });

  protected readonly issueType = signal<IssueType>('Service');
  protected readonly locationId = signal<number | null>(null);
  protected readonly issueDate = signal(this.today);
  protected readonly remarks = signal('');
  protected readonly callText = signal('');
  protected readonly callOptions = signal<ReservationOwner[]>([]);
  protected readonly context = signal<IssueContext | null>(null);
  protected readonly engineerId = signal<number | null>(null);
  protected readonly lines = signal<Line[]>([this.newLine()]);
  protected readonly busy = signal(false);
  private readonly call$ = new Subject<string>();
  /** The chosen call; null drops a load still in flight. */
  private readonly picked$ = new Subject<number | null>();

  constructor() {
    this.call$
      .pipe(
        debounceTime(250),
        switchMap((text) =>
          this.api.call(listReservationOwners, { search: text || null }).pipe(
            map((rows) =>
              rows.filter((r) => r.reservedForType === 'Service call'),
            ),
            catchError(() => of([] as ReservationOwner[])),
          ),
        ),
      )
      .subscribe((rows) => this.callOptions.set(rows));
    this.picked$
      .pipe(
        switchMap((serviceCallId) =>
          serviceCallId === null
            ? EMPTY
            : this.api.call(getIssueContext, { serviceCallId }).pipe(
                switchMap((context) =>
                  this.requestLines(context.partRequests).pipe(
                    map((lines) => ({ context, lines })),
                  ),
                ),
                catchError(() => EMPTY),
              ),
        ),
      )
      .subscribe(({ context, lines }) => {
        this.context.set(context);
        const lead = context.engineers.find((e) => e.isLead);
        this.engineerId.set(lead?.employeeId ?? null);
        // Lines typed by hand stay, after the requested parts.
        const typed = this.lines().filter((l) => l.item.value);
        const all = [...lines, ...typed];
        this.lines.set(all.length ? all : [this.newLine()]);
      });
  }

  protected setType(type: IssueType): void {
    this.issueType.set(type);
    if (type !== 'Service') {
      this.context.set(null);
      this.engineerId.set(null);
      this.callText.set('');
      this.dropCall();
    }
  }

  protected onCallType(text: string): void {
    this.callText.set(text);
    this.context.set(null);
    this.dropCall();
    this.call$.next(text.trim());
  }

  protected readonly callNumber = (
    call: ReservationOwner | string | null,
  ): string => (typeof call === 'string' ? call : (call?.number ?? ''));

  protected pickCall(call: ReservationOwner): void {
    this.callText.set(call.number);
    this.context.set(null);
    this.dropCall();
    this.picked$.next(call.id);
  }

  protected used(partRequestId: number): boolean {
    return this.lines().some((l) => l.partRequestId === partRequestId);
  }

  protected addFromRequest(request: IssuePartRequest): void {
    this.requestLines([request]).subscribe((added) => {
      const lines = this.lines().filter((l) => l.item.value);
      if (added.length) this.lines.set([...lines, ...added]);
    });
  }

  protected add(): void {
    this.lines.update((lines) => [...lines, this.newLine()]);
  }

  protected remove(index: number): void {
    this.lines.update((lines) => lines.filter((_, i) => i !== index));
  }

  protected patch(index: number, change: Partial<Line>): void {
    this.lines.update((lines) =>
      lines.map((l, i) => (i === index ? { ...l, ...change } : l)),
    );
  }

  protected canSave(): boolean {
    const lines = this.lines();
    if (!this.locationId() || !lines.length) return false;
    if (this.issueType() === 'Service' && !this.context()) return false;
    return lines.every((l) => !!l.item.value && n0(l.quantity) > 0);
  }

  protected save(): void {
    const locationId = this.locationId();
    if (!locationId || !this.canSave()) return;
    const context = this.context();
    this.busy.set(true);
    this.api
      .call(createStockIssue, {
        body: {
          fromLocationId: locationId,
          issueType: this.issueType(),
          serviceCallId:
            this.issueType() === 'Service'
              ? (context?.serviceCallId ?? null)
              : null,
          issuedToEmployeeId: this.engineerId(),
          issueDate: this.issueDate() || null,
          remarks: this.remarks().trim() || null,
          lines: this.lines().map((l) => ({
            itemId: l.item.value!.id,
            quantity: l.quantity,
            servicePartRequestId: l.partRequestId,
            serialIds: l.serialIds.length ? l.serialIds : null,
            remarks: l.remarks.trim() || null,
          })),
        },
      })
      .pipe(
        finalize(() => this.busy.set(false)),
        catchError(() => EMPTY),
      )
      .subscribe(
        (issue) =>
          void this.router.navigate(['/inventory/stock-issues', issue.id]),
      );
  }

  /** A line for each request that names an item from the item list. */
  private requestLines(requests: IssuePartRequest[]): Observable<Line[]> {
    const lines = requests.map((request) => {
      if (!request.itemCode) return of(null);
      return this.api
        .call(listItems, { search: request.itemCode, pageSize: 10 })
        .pipe(
          map((page) => {
            const item = page.items.find((i) => i.id === request.itemId);
            if (!item) return null;
            const line = this.newLine();
            line.item.setValue(item);
            line.quantity = String(n0(request.quantity));
            line.partRequestId = request.id;
            return line;
          }),
          catchError(() => of(null)),
        );
    });
    return lines.length
      ? forkJoin(lines).pipe(map((rows) => rows.filter((l) => l !== null)))
      : of([]);
  }

  /** Forget the previous call: its requested parts can't be issued to another. */
  private dropCall(): void {
    this.picked$.next(null);
    const kept = this.lines().filter((l) => !l.partRequestId);
    this.lines.set(kept.length ? kept : [this.newLine()]);
  }

  private newLine(): Line {
    const item = new FormControl<ItemListItem | null>(null);
    // The template reads the picked item (serialized or not): redraw when it changes.
    item.valueChanges.subscribe(() => this.lines.update((lines) => [...lines]));
    return {
      item,
      quantity: '1',
      partRequestId: null,
      serialIds: [],
      remarks: '',
    };
  }
}
