import {
  AfterViewInit,
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  OnDestroy,
  inject,
  signal,
  viewChild,
} from '@angular/core';
import { MatButtonModule } from '@angular/material/button';
import { MatDialog, MatDialogModule, MatDialogRef } from '@angular/material/dialog';
import { Observable } from 'rxjs';

/** The browser's own QR reader (Chrome on Android, Safari 17+ ...). Where it is missing, type the tag instead. */
interface Detector {
  detect(source: HTMLVideoElement): Promise<{ rawValue: string }[]>;
}
type DetectorConstructor = new (options: { formats: string[] }) => Detector;

export function cameraScanSupported(): boolean {
  return typeof window !== 'undefined' && 'BarcodeDetector' in window && !!navigator.mediaDevices?.getUserMedia;
}

/** Reads one QR code with the back camera. Closes with the code read, or nothing when cancelled. */
@Component({
  selector: 'trishul-qr-camera-dialog',
  imports: [MatDialogModule, MatButtonModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h2 mat-dialog-title>Scan QR label</h2>
    <mat-dialog-content>
      <video #video class="video" autoplay muted playsinline></video>
      <p class="hint">{{ message() }}</p>
    </mat-dialog-content>
    <mat-dialog-actions align="end">
      <button mat-button type="button" mat-dialog-close>Cancel</button>
    </mat-dialog-actions>
  `,
  styles: `
    .video {
      width: 100%;
      max-height: 60vh;
      border-radius: var(--mat-sys-corner-medium);
      background: #000;
    }
    .hint {
      margin: 0.5rem 0 0;
      color: var(--mat-sys-on-surface-variant);
    }
  `,
})
export class QrCameraDialog implements AfterViewInit, OnDestroy {
  private readonly ref = inject(MatDialogRef<QrCameraDialog, string>);
  private readonly video = viewChild.required<ElementRef<HTMLVideoElement>>('video');
  protected readonly message = signal('Point the camera at the QR label.');
  private stream: MediaStream | null = null;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private stopped = false;

  async ngAfterViewInit(): Promise<void> {
    try {
      this.stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' }, audio: false });
      const element = this.video().nativeElement;
      element.srcObject = this.stream;
      await element.play();
      const Ctor = (window as unknown as { BarcodeDetector: DetectorConstructor }).BarcodeDetector;
      this.look(new Ctor({ formats: ['qr_code'] }), element);
    } catch {
      this.message.set('The camera could not be opened. Allow camera access, or type the tag instead.');
    }
  }

  private look(detector: Detector, element: HTMLVideoElement): void {
    if (this.stopped) return;
    detector
      .detect(element)
      .then((codes) => {
        const value = codes[0]?.rawValue?.trim();
        if (value) {
          this.ref.close(value);
        } else {
          this.timer = setTimeout(() => this.look(detector, element), 250);
        }
      })
      .catch(() => (this.timer = setTimeout(() => this.look(detector, element), 500)));
  }

  ngOnDestroy(): void {
    this.stopped = true;
    if (this.timer) clearTimeout(this.timer);
    this.stream?.getTracks().forEach((track) => track.stop());
  }
}

export function openQrCamera(dialog: MatDialog): Observable<string | undefined> {
  return dialog
    .open<QrCameraDialog, void, string>(QrCameraDialog, { width: '28rem', maxWidth: '95vw', autoFocus: false })
    .afterClosed();
}
