import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  signal,
  untracked,
} from '@angular/core';
import { FormControl, ReactiveFormsModule } from '@angular/forms';
import { MatButton } from '@angular/material/button';
import { MatIcon } from '@angular/material/icon';
import { Router, RouterLink } from '@angular/router';
import {
  ApiClient,
  ItemDetail,
  ItemListItem,
  getItem,
} from '@trishul/core-api';
import { PageHeader } from '@trishul/shared-ui';
import { ItemPicker } from '@trishul/inventory-data-access';
import { EMPTY, catchError } from 'rxjs';
import { ItemStatusPanel } from './item-status-panel';

/**
 * Quick look-up: pick an item and see where it is, what is on order and what is wanted.
 * The item is kept in the address (?itemId=), so the page can be bookmarked or shared.
 */
@Component({
  selector: 'trishul-item-status-page',
  imports: [
    ReactiveFormsModule,
    RouterLink,
    MatButton,
    MatIcon,
    PageHeader,
    ItemPicker,
    ItemStatusPanel,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: '../../../data-access/src/lib/inventory.scss',
  styles: `
    .pick {
      max-width: 560px;
      margin-bottom: 16px;
    }
    .item-line {
      display: flex;
      align-items: center;
      gap: 12px;
      flex-wrap: wrap;
      margin-bottom: 12px;
    }
    .item-line h2 {
      margin: 0;
      font-size: 1.15rem;
    }
  `,
  template: `
    <trishul-page-header
      title="Item status"
      subtitle="Stock by branch and location, demand, on order and age"
    />
    <div class="pick">
      <trishul-item-picker
        label="Item"
        [stockOnly]="false"
        [formControl]="picker"
      />
    </div>
    @if (selectedId(); as id) {
      @if (item(); as i) {
        <div class="item-line">
          <h2>{{ i.itemCode }} · {{ i.description }}</h2>
          <span class="muted"
            >{{ i.categoryName }} · {{ i.principalCode ?? 'Common item'
            }}{{ i.oemPartNumber ? ' · OEM ' + i.oemPartNumber : '' }}</span
          >
          <a mat-stroked-button [routerLink]="['/inventory/items', id]"
            ><mat-icon>open_in_new</mat-icon>Open item</a
          >
        </div>
      }
      <trishul-item-status-panel [itemId]="id" />
    } @else {
      <p class="muted">
        Type an item code, description or OEM part number and pick it from the
        list.
      </p>
    }
  `,
})
export class ItemStatusPage {
  private readonly api = inject(ApiClient);
  private readonly router = inject(Router);

  /** From the address: ?itemId=123. */
  readonly itemId = input<string>();

  protected readonly picker = new FormControl<ItemListItem | null>(null);
  protected readonly item = signal<ItemDetail | null>(null);
  protected readonly selectedId = computed(() => {
    const id = Number(this.itemId());
    return Number.isInteger(id) && id > 0 ? id : null;
  });

  constructor() {
    this.picker.valueChanges.subscribe((picked) => {
      if (picked && picked.id !== this.selectedId()) {
        this.router.navigate([], { queryParams: { itemId: picked.id } });
      }
    });
    effect(() => {
      const id = this.selectedId();
      untracked(() => this.loadItem(id));
    });
  }

  private loadItem(id: number | null): void {
    this.item.set(null);
    if (id === null) return;
    this.api
      .call(getItem, { itemId: id })
      .pipe(catchError(() => EMPTY))
      .subscribe((i) => this.item.set(i));
  }
}
