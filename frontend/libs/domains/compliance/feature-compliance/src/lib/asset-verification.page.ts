import { DatePipe } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ElementRef,
  computed,
  effect,
  inject,
  input,
  signal,
  viewChild,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton, MatIconButton } from '@angular/material/button';
import { MatButtonToggle, MatButtonToggleGroup } from '@angular/material/button-toggle';
import { MatDialog } from '@angular/material/dialog';
import { MatFormField, MatHint, MatLabel, MatPrefix } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatProgressBar } from '@angular/material/progress-bar';
import { MatSnackBar } from '@angular/material/snack-bar';
import { MatTooltip } from '@angular/material/tooltip';
import { RouterLink } from '@angular/router';
import { filter, switchMap } from 'rxjs';
import {
  AssetApi,
  AssetVerificationDetail,
  AssetVerificationLineOut,
  VERIFICATION_SEVERITY,
  VerificationResult,
} from '@trishul/compliance-data-access';
import { PageHeader, StatusBadge, confirmAction } from '@trishul/shared-ui';
import { cameraScanSupported, openQrCamera } from './qr-camera.dialog';

type Filter = 'All' | 'To check' | 'Problems' | 'Found';

/**
 * One verification round. Scan each QR label (a hardware scanner types the tag and presses Enter; on a phone, the
 * camera button reads it), or type the tag. Unchecked assets come first; closing marks the rest Not found.
 */
@Component({
  selector: 'trishul-asset-verification-page',
  imports: [
    DatePipe,
    FormsModule,
    RouterLink,
    MatButton,
    MatIconButton,
    MatButtonToggleGroup,
    MatButtonToggle,
    MatFormField,
    MatLabel,
    MatHint,
    MatPrefix,
    MatInput,
    MatIcon,
    MatProgressBar,
    MatTooltip,
    PageHeader,
    StatusBadge,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <trishul-page-header [title]="round()?.title ?? 'Asset verification'" [subtitle]="subtitle()">
      <a mat-button routerLink="/compliance/asset-verification"><mat-icon>arrow_back</mat-icon>All rounds</a>
      @if (round()?.canScan) {
        <button mat-flat-button type="button" (click)="close()"><mat-icon>task_alt</mat-icon>Close round</button>
      }
    </trishul-page-header>

    <div class="progress">
      @if (busy()) {
        <mat-progress-bar mode="indeterminate" />
      }
    </div>

    @if (round(); as r) {
      <section class="counts" aria-label="Progress">
        <div><span class="value">{{ r.counts.found }}</span>Found</div>
        <div [class.warn]="r.counts.damaged"><span class="value">{{ r.counts.damaged }}</span>Damaged</div>
        <div [class.info]="r.counts.moved"><span class="value">{{ r.counts.moved }}</span>Moved here</div>
        <div [class.bad]="r.counts.notFound"><span class="value">{{ r.counts.notFound }}</span>Not found</div>
        <div><span class="value">{{ r.counts.unchecked }}</span>To check</div>
      </section>

      @if (r.canScan) {
        <section class="scan">
          <mat-form-field appearance="outline" class="code">
            <mat-icon matPrefix>qr_code_scanner</mat-icon>
            <mat-label>Scan or type the asset tag</mat-label>
            <input #code matInput [(ngModel)]="codeText" (keydown.enter)="scan()" autocomplete="off" [disabled]="busy()" />
            <mat-hint>A scanner types the tag and presses Enter</mat-hint>
          </mat-form-field>
          <mat-button-toggle-group [(ngModel)]="scanAs" aria-label="Mark scanned assets as">
            <mat-button-toggle value="Found">Found</mat-button-toggle>
            <mat-button-toggle value="Damaged">Damaged</mat-button-toggle>
          </mat-button-toggle-group>
          @if (camera) {
            <button mat-stroked-button type="button" (click)="useCamera()"><mat-icon>photo_camera</mat-icon>Camera</button>
          }
        </section>
        @if (lastMessage(); as m) {
          <p class="last" [class.bad]="lastFailed()">{{ m }}</p>
        }
      } @else if (r.status === 'Closed') {
        <p class="note">Closed {{ r.closedAt | date: 'dd MMM yyyy' }} by {{ r.closedByName }}.{{ r.notes ? ' ' + r.notes : '' }}</p>
      }

      <div class="filters">
        <mat-button-toggle-group [(ngModel)]="show" aria-label="Show">
          @for (f of filters; track f) {
            <mat-button-toggle [value]="f">{{ f }}</mat-button-toggle>
          }
        </mat-button-toggle-group>
      </div>

      <div class="table-card">
        @for (line of shown(); track line.id) {
          <div class="line">
            <div class="what">
              <strong>{{ line.assetTag }}</strong> {{ line.description }}
              <span class="muted">
                {{ line.categoryName ?? '' }}{{ line.locationText ? ' · ' + line.locationText : '' }}{{
                  line.holderName ? ' · held by ' + line.holderName : ''
                }}
                @if (line.result === 'Moved') { · registered at {{ line.registeredBranchName }} }
                @if (line.checkedAt) { · {{ line.checkedAt | date: 'dd MMM, HH:mm' }} {{ line.checkedByName ?? '' }} }
                @if (line.note) { · {{ line.note }} }
              </span>
            </div>
            @if (line.result) {
              <trishul-status-badge [status]="resultOf(line)" [severities]="severity" />
            } @else {
              <span class="muted">To check</span>
            }
            @if (r.canScan && line.result !== 'Moved') {
              <button mat-icon-button type="button" matTooltip="Found" aria-label="Mark found" (click)="mark(line, 'Found')"><mat-icon>check_circle</mat-icon></button>
              <button mat-icon-button type="button" matTooltip="Damaged" aria-label="Mark damaged" (click)="mark(line, 'Damaged')"><mat-icon>report</mat-icon></button>
              <button mat-icon-button type="button" matTooltip="Not found" aria-label="Mark not found" (click)="mark(line, 'Not found')"><mat-icon>help</mat-icon></button>
            }
          </div>
        } @empty {
          <p class="empty">Nothing here.</p>
        }
      </div>
    }
  `,
  styleUrl: './compliance-table.scss',
  styles: `
    .counts {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(7rem, 1fr));
      gap: 0.5rem;
      margin-bottom: 1rem;
      div {
        display: flex;
        flex-direction: column;
        padding: 0.5rem 0.75rem;
        border: 1px solid var(--mat-sys-outline-variant);
        border-radius: var(--mat-sys-corner-medium);
        background: var(--mat-sys-surface);
        font: var(--mat-sys-label-medium);
      }
      .value {
        font: var(--mat-sys-headline-small);
      }
      .warn {
        border-color: var(--trishul-warn);
      }
      .info {
        border-color: var(--trishul-info);
      }
      .bad {
        border-color: var(--trishul-danger);
      }
    }
    .scan {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 0.75rem;
      .code {
        flex: 1 1 18rem;
      }
    }
    .last {
      font: var(--mat-sys-title-small);
      color: var(--trishul-success);
      &.bad {
        color: var(--trishul-danger);
      }
    }
    .line {
      display: flex;
      align-items: center;
      gap: 0.5rem;
      padding: 0.5rem 0.75rem;
      border-bottom: 1px solid var(--mat-sys-outline-variant);
      .what {
        display: flex;
        flex: 1;
        flex-direction: column;
        min-width: 0;
      }
    }
    .note {
      color: var(--mat-sys-on-surface-variant);
    }
  `,
})
export class AssetVerificationPage {
  /** From the route (:verificationId). */
  readonly verificationId = input<string>();

  private readonly api = inject(AssetApi);
  private readonly dialog = inject(MatDialog);
  private readonly snackBar = inject(MatSnackBar);
  private readonly codeInput = viewChild<ElementRef<HTMLInputElement>>('code');

  protected readonly camera = cameraScanSupported();
  protected readonly severity = VERIFICATION_SEVERITY;
  protected readonly filters: readonly Filter[] = ['All', 'To check', 'Problems', 'Found'];
  protected readonly round = signal<AssetVerificationDetail | null>(null);
  protected readonly busy = signal(false);
  protected readonly lastMessage = signal<string | null>(null);
  protected readonly lastFailed = signal(false);
  protected codeText = '';
  protected scanAs: 'Found' | 'Damaged' = 'Found';
  private readonly filterValue = signal<Filter>('All');

  protected get show(): Filter {
    return this.filterValue();
  }
  protected set show(value: Filter) {
    this.filterValue.set(value);
  }

  protected readonly subtitle = computed(() => {
    const r = this.round();
    if (!r) return '';
    return `${r.branchName} · started ${new Date(r.startedAt).toLocaleDateString()} by ${r.startedByName ?? '—'} · ${r.status}`;
  });

  protected readonly shown = computed(() => {
    const lines = this.round()?.lines ?? [];
    switch (this.filterValue()) {
      case 'To check':
        return lines.filter((l) => !l.result);
      case 'Problems':
        return lines.filter((l) => l.result === 'Damaged' || l.result === 'Not found' || l.result === 'Moved');
      case 'Found':
        return lines.filter((l) => l.result === 'Found');
      default:
        return lines;
    }
  });

  constructor() {
    effect(() => {
      const id = Number(this.verificationId());
      if (id > 0) this.load(id);
    });
    inject(DestroyRef).onDestroy(() => {
      if (this.watchId !== null) navigator.geolocation.clearWatch(this.watchId);
    });
  }

  private load(id: number): void {
    this.busy.set(true);
    this.api.verification(id).subscribe({
      next: (r) => {
        this.round.set(r);
        this.busy.set(false);
        setTimeout(() => this.codeInput()?.nativeElement.focus());
      },
      error: () => this.busy.set(false),
    });
  }

  protected resultOf(line: AssetVerificationLineOut): VerificationResult {
    return line.result as VerificationResult;
  }

  protected scan(code = this.codeText): void {
    const r = this.round();
    const text = code.trim();
    if (!r || !text || this.busy()) return;
    this.busy.set(true);
    const position = this.position();
    this.api
      .scan(r.id, { code: text, result: this.scanAs, latitude: position?.lat ?? null, longitude: position?.lng ?? null })
      .subscribe({
        next: (result) => {
          this.lastMessage.set(result.message);
          this.lastFailed.set(false);
          this.codeText = '';
          this.busy.set(false);
          this.load(r.id);
        },
        error: () => {
          this.lastMessage.set(`${text}: not checked (see the message above).`);
          this.lastFailed.set(true);
          this.codeText = '';
          this.busy.set(false);
          setTimeout(() => this.codeInput()?.nativeElement.focus());
        },
      });
  }

  protected useCamera(): void {
    openQrCamera(this.dialog)
      .pipe(filter(Boolean))
      .subscribe((code) => this.scan(code));
  }

  protected mark(line: AssetVerificationLineOut, result: VerificationResult): void {
    this.api.markLine(line.id, { result }).subscribe(() => {
      const r = this.round();
      if (r) this.load(r.id);
    });
  }

  protected close(): void {
    const r = this.round();
    if (!r) return;
    confirmAction(this.dialog, {
      title: 'Close this round?',
      message: `${r.counts.unchecked} assets still to check will be marked Not found. The round can't be changed after.`,
      confirmText: 'Close round',
      destructive: r.counts.unchecked > 0,
    })
      .pipe(
        filter(Boolean),
        switchMap(() => this.api.closeVerification(r.id, {})),
      )
      .subscribe((closed) => {
        this.round.set(closed);
        this.snackBar.open('Round closed', 'OK', { duration: 4000 });
      });
  }

  /** The last known position, kept from the browser (asked once), to note where each asset was checked. */
  private positionCache: { lat: string; lng: string } | null = null;
  private watchId: number | null = null;
  private position(): { lat: string; lng: string } | null {
    if (this.watchId === null && 'geolocation' in navigator) {
      this.watchId = navigator.geolocation.watchPosition(
        (p) => (this.positionCache = { lat: p.coords.latitude.toFixed(6), lng: p.coords.longitude.toFixed(6) }),
        () => (this.positionCache = null),
        { enableHighAccuracy: false, maximumAge: 60_000 },
      );
    }
    return this.positionCache;
  }
}
