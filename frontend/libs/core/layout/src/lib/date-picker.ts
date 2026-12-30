import {
  OverlayRef,
  createFlexibleConnectedPositionStrategy,
  createOverlayRef,
  createRepositionScrollStrategy,
} from '@angular/cdk/overlay';
import { ComponentPortal } from '@angular/cdk/portal';
import { DOCUMENT, Injector, inject } from '@angular/core';
import type { DateFieldCalendar } from './date-field-calendar';
import { isDateFieldKind } from './date-field-value';

/**
 * Every date field in the app opens the same calendar: clicking anywhere in an <input> of type date, month
 * or datetime-local (or Space, F4 or Alt+Down in it) shows it instead of the browser's own popup. The field
 * stays a plain input, so typing, min / max, validation and the yyyy-mm-dd value work as before, and new
 * screens need nothing extra. Call once at start-up. Fields built on mat-datepicker are left alone.
 */
export function installDatePickers(): void {
  const document = inject(DOCUMENT);
  const injector = inject(Injector);
  let open: { field: HTMLInputElement; overlay: OverlayRef; focus: () => void } | null = null;
  let latest: HTMLInputElement | null = null;

  const close = (): void => {
    latest = null;
    open?.overlay.dispose();
    open = null;
  };

  const show = async (
    field: HTMLInputElement,
    keyboard: boolean,
  ): Promise<void> => {
    if (open?.field === field) {
      if (keyboard) open.focus();
      return;
    }
    close();
    latest = field;
    const { DateFieldCalendar } = await import('./date-field-calendar');
    // Closed, moved to another field or left the screen while the calendar was loading.
    if (latest !== field || !field.isConnected || !isDateFieldKind(field.type))
      return;

    const overlay = createOverlayRef(injector, {
      positionStrategy: createFlexibleConnectedPositionStrategy(
        injector,
        field.closest<HTMLElement>('.mat-mdc-text-field-wrapper') ?? field,
      )
        .withPositions([
          { originX: 'start', originY: 'bottom', overlayX: 'start', overlayY: 'top', offsetY: 4 },
          { originX: 'start', originY: 'top', overlayX: 'start', overlayY: 'bottom', offsetY: -4 },
          { originX: 'end', originY: 'bottom', overlayX: 'end', overlayY: 'top', offsetY: 4 },
          { originX: 'end', originY: 'top', overlayX: 'end', overlayY: 'bottom', offsetY: -4 },
        ])
        .withViewportMargin(8)
        .withPush(true),
      scrollStrategy: createRepositionScrollStrategy(injector),
      disposeOnNavigation: true,
    });
    const ref = overlay.attach(
      new ComponentPortal<DateFieldCalendar>(DateFieldCalendar),
    );
    const calendar = ref.instance;
    calendar.kind.set(field.type);
    calendar.value.set(field.value);
    calendar.min.set(field.min);
    calendar.max.set(field.max);
    calendar.clearable.set(!field.required);
    calendar.picked.subscribe((value) => {
      field.value = value;
      // What a user's own typing sends, so ngModel, reactive forms and (change) handlers all hear it.
      field.dispatchEvent(new Event('input', { bubbles: true }));
      field.dispatchEvent(new Event('change', { bubbles: true }));
    });
    calendar.done.subscribe(() => {
      close();
      field.focus();
    });
    overlay.keydownEvents().subscribe((event) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        close();
        field.focus();
      } else if (event.key === 'Tab' && event.target === field) {
        close();
      }
    });
    // Typing in the field moves the calendar along.
    const follow = () => calendar.value.set(field.value);
    field.addEventListener('input', follow);
    overlay.detachments().subscribe(() => {
      field.removeEventListener('input', follow);
      if (open?.overlay === overlay) open = null;
    });
    open = { field, overlay, focus: () => calendar.focus() };
    ref.changeDetectorRef.detectChanges();
    overlay.updatePosition();
    if (keyboard) calendar.focus();
  };

  // Capture phase: a dialog or table row that stops the event must not leave the browser's popup in place.
  document.addEventListener(
    'click',
    (event) => {
      const target = event.target as Element | null;
      if (open?.overlay.overlayElement.contains(target)) return;
      const field = dateField(target);
      if (field) {
        event.preventDefault();
        void show(field, false);
        return;
      }
      if (!open) return;
      close();
      // Dismissing the calendar must not also dismiss the dialog the field is in.
      if (target?.classList.contains('cdk-overlay-backdrop'))
        event.stopPropagation();
    },
    true,
  );
  document.addEventListener(
    'keydown',
    (event) => {
      const opens =
        event.key === ' ' ||
        event.key === 'F4' ||
        (event.key === 'ArrowDown' && event.altKey);
      const field = opens ? dateField(event.target as Element | null) : null;
      if (!field) return;
      event.preventDefault();
      void show(field, true);
    },
    true,
  );
}

/** The date field an event is on, when the user may change it and it isn't inside the calendar itself. */
function dateField(target: Element | null): HTMLInputElement | null {
  return target instanceof HTMLInputElement &&
    isDateFieldKind(target.type) &&
    !target.disabled &&
    !target.readOnly
    ? target
    : null;
}
