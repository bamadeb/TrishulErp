import {
  ChangeDetectionStrategy,
  Component,
  inject,
  signal,
} from '@angular/core';
import {
  FormControl,
  FormGroup,
  ReactiveFormsModule,
  Validators,
} from '@angular/forms';
import { MatButton } from '@angular/material/button';
import { MatFormField, MatLabel } from '@angular/material/form-field';
import { MatInput } from '@angular/material/input';
import { MatOption, MatSelect } from '@angular/material/select';
import { MatSlideToggle } from '@angular/material/slide-toggle';
import { MatTab, MatTabGroup } from '@angular/material/tabs';
import {
  ApiClient,
  CampaignOut,
  CompetitorOut,
  FinancerOut,
  LeadSourceOut,
  createCampaign,
  createCompetitor,
  createFinancer,
  createLeadSource,
  listCampaigns,
  listCompetitors,
  listFinancers,
  listLeadSources,
  updateCampaign,
  updateCompetitor,
  updateFinancer,
  updateLeadSource,
  withRowVersion,
} from '@trishul/core-api';
import { PresalesLookups } from '@trishul/presales-data-access';
import { PageHeader } from '@trishul/shared-ui';
import {
  CAMPAIGN_TYPES,
  FINANCER_TYPES,
  SOURCE_TYPES,
} from './presales.shared';

/** Lead sources, campaigns and competitors: the lists a salesperson picks from. */
@Component({
  selector: 'trishul-presales-masters-page',
  imports: [
    ReactiveFormsModule,
    MatButton,
    MatFormField,
    MatLabel,
    MatInput,
    MatSelect,
    MatOption,
    MatSlideToggle,
    MatTabGroup,
    MatTab,
    PageHeader,
  ],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styleUrl: './presales.scss',
  template: `
    <trishul-page-header
      title="Pre-sales lists"
      subtitle="Where leads come from, campaigns and competitors"
    />
    <mat-tab-group animationDuration="0">
      <mat-tab label="Lead sources">
        <div class="card">
          <form
            [formGroup]="sourceForm"
            class="form-grid"
            (ngSubmit)="saveSource()"
          >
            <mat-form-field appearance="outline">
              <mat-label>Code</mat-label>
              <input matInput formControlName="code" maxlength="20" />
            </mat-form-field>
            <mat-form-field appearance="outline">
              <mat-label>Name</mat-label>
              <input matInput formControlName="name" maxlength="80" />
            </mat-form-field>
            <mat-form-field appearance="outline">
              <mat-label>Type</mat-label>
              <mat-select formControlName="sourceType">
                @for (t of sourceTypes; track t) {
                  <mat-option [value]="t">{{ t }}</mat-option>
                }
              </mat-select>
            </mat-form-field>
            <mat-slide-toggle formControlName="isActive"
              >Active</mat-slide-toggle
            >
            <div class="form-actions">
              @if (editingSource()) {
                <button mat-button type="button" (click)="resetSource()">
                  Cancel
                </button>
              }
              <button
                mat-flat-button
                type="submit"
                [disabled]="sourceForm.invalid"
              >
                {{ editingSource() ? 'Save' : 'Add source' }}
              </button>
            </div>
          </form>
          <table class="plain">
            <thead>
              <tr>
                <th>Code</th>
                <th>Name</th>
                <th>Type</th>
                <th>Active</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              @for (s of sources(); track s.id) {
                <tr>
                  <td>{{ s.code }}</td>
                  <td>{{ s.name }}</td>
                  <td>{{ s.sourceType }}</td>
                  <td>{{ s.isActive ? 'Yes' : 'No' }}</td>
                  <td class="actions">
                    <button mat-button (click)="editSource(s)">Edit</button>
                  </td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      </mat-tab>
      <mat-tab label="Campaigns">
        <div class="card">
          <form
            [formGroup]="campaignForm"
            class="form-grid"
            (ngSubmit)="saveCampaign()"
          >
            <mat-form-field appearance="outline">
              <mat-label>Name</mat-label>
              <input matInput formControlName="name" maxlength="120" />
            </mat-form-field>
            <mat-form-field appearance="outline">
              <mat-label>Type</mat-label>
              <mat-select formControlName="campaignType">
                @for (t of campaignTypes; track t) {
                  <mat-option [value]="t">{{ t }}</mat-option>
                }
              </mat-select>
            </mat-form-field>
            <mat-form-field appearance="outline">
              <mat-label>Start</mat-label>
              <input matInput type="date" formControlName="startDate" />
            </mat-form-field>
            <mat-form-field appearance="outline">
              <mat-label>End</mat-label>
              <input matInput type="date" formControlName="endDate" />
            </mat-form-field>
            <mat-form-field appearance="outline">
              <mat-label>Budget</mat-label>
              <input matInput type="number" min="0" formControlName="budget" />
            </mat-form-field>
            <mat-slide-toggle formControlName="isActive"
              >Active</mat-slide-toggle
            >
            <div class="form-actions">
              @if (editingCampaign()) {
                <button mat-button type="button" (click)="resetCampaign()">
                  Cancel
                </button>
              }
              <button
                mat-flat-button
                type="submit"
                [disabled]="campaignForm.invalid"
              >
                {{ editingCampaign() ? 'Save' : 'Add campaign' }}
              </button>
            </div>
          </form>
          <table class="plain">
            <thead>
              <tr>
                <th>Name</th>
                <th>Type</th>
                <th>Dates</th>
                <th>Budget</th>
                <th>Active</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              @for (c of campaigns(); track c.id) {
                <tr>
                  <td>{{ c.name }}</td>
                  <td>{{ c.campaignType }}</td>
                  <td>{{ c.startDate ?? '—' }} to {{ c.endDate ?? '—' }}</td>
                  <td class="num">{{ c.budget ?? '—' }}</td>
                  <td>{{ c.isActive ? 'Yes' : 'No' }}</td>
                  <td class="actions">
                    <button mat-button (click)="editCampaign(c)">Edit</button>
                  </td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      </mat-tab>
      <mat-tab label="Competitors">
        <div class="card">
          <form
            [formGroup]="competitorForm"
            class="form-grid"
            (ngSubmit)="saveCompetitor()"
          >
            <mat-form-field appearance="outline">
              <mat-label>Name</mat-label>
              <input matInput formControlName="name" maxlength="80" />
            </mat-form-field>
            <mat-form-field appearance="outline" class="wide">
              <mat-label>Notes</mat-label>
              <input matInput formControlName="notes" maxlength="300" />
            </mat-form-field>
            <mat-slide-toggle formControlName="isActive"
              >Active</mat-slide-toggle
            >
            <div class="form-actions">
              @if (editingCompetitor()) {
                <button mat-button type="button" (click)="resetCompetitor()">
                  Cancel
                </button>
              }
              <button
                mat-flat-button
                type="submit"
                [disabled]="competitorForm.invalid"
              >
                {{ editingCompetitor() ? 'Save' : 'Add competitor' }}
              </button>
            </div>
          </form>
          <table class="plain">
            <thead>
              <tr>
                <th>Name</th>
                <th>Notes</th>
                <th>Active</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              @for (c of competitors(); track c.id) {
                <tr>
                  <td>{{ c.name }}</td>
                  <td>{{ c.notes ?? '' }}</td>
                  <td>{{ c.isActive ? 'Yes' : 'No' }}</td>
                  <td class="actions">
                    <button mat-button (click)="editCompetitor(c)">Edit</button>
                  </td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      </mat-tab>
      <mat-tab label="Financers">
        <div class="card">
          <form
            [formGroup]="financerForm"
            class="form-grid"
            (ngSubmit)="saveFinancer()"
          >
            <mat-form-field appearance="outline">
              <mat-label>Code</mat-label>
              <input matInput formControlName="code" maxlength="20" />
            </mat-form-field>
            <mat-form-field appearance="outline">
              <mat-label>Name</mat-label>
              <input matInput formControlName="name" maxlength="120" />
            </mat-form-field>
            <mat-form-field appearance="outline">
              <mat-label>Type</mat-label>
              <mat-select formControlName="financerType">
                @for (t of financerTypes; track t) {
                  <mat-option [value]="t">{{ t }}</mat-option>
                }
              </mat-select>
            </mat-form-field>
            <mat-form-field appearance="outline">
              <mat-label>Contact person</mat-label>
              <input matInput formControlName="contactPerson" maxlength="100" />
            </mat-form-field>
            <mat-form-field appearance="outline">
              <mat-label>Phone</mat-label>
              <input matInput formControlName="phone" maxlength="15" />
            </mat-form-field>
            <mat-form-field appearance="outline">
              <mat-label>Email</mat-label>
              <input
                matInput
                type="email"
                formControlName="email"
                maxlength="120"
              />
            </mat-form-field>
            <mat-slide-toggle formControlName="isEmpanelled"
              >Empanelled with us</mat-slide-toggle
            >
            <mat-slide-toggle formControlName="isActive"
              >Active</mat-slide-toggle
            >
            <div class="form-actions">
              @if (editingFinancer()) {
                <button mat-button type="button" (click)="resetFinancer()">
                  Cancel
                </button>
              }
              <button
                mat-flat-button
                type="submit"
                [disabled]="financerForm.invalid"
              >
                {{ editingFinancer() ? 'Save' : 'Add financer' }}
              </button>
            </div>
          </form>
          <table class="plain">
            <thead>
              <tr>
                <th>Code</th>
                <th>Name</th>
                <th>Type</th>
                <th>Contact</th>
                <th>Active</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              @for (f of financers(); track f.id) {
                <tr>
                  <td>{{ f.code }}</td>
                  <td>{{ f.name }}</td>
                  <td>{{ f.financerType }}</td>
                  <td>{{ f.contactPerson ?? '' }} {{ f.phone ?? '' }}</td>
                  <td>{{ f.isActive ? 'Yes' : 'No' }}</td>
                  <td class="actions">
                    <button mat-button (click)="editFinancer(f)">Edit</button>
                  </td>
                </tr>
              }
            </tbody>
          </table>
        </div>
      </mat-tab>
    </mat-tab-group>
  `,
})
export class PresalesMastersPage {
  private readonly api = inject(ApiClient);
  private readonly lookups = inject(PresalesLookups);
  protected readonly sourceTypes = SOURCE_TYPES;
  protected readonly campaignTypes = CAMPAIGN_TYPES;
  protected readonly sources = signal<LeadSourceOut[]>([]);
  protected readonly campaigns = signal<CampaignOut[]>([]);
  protected readonly competitors = signal<CompetitorOut[]>([]);
  protected readonly editingSource = signal<LeadSourceOut | null>(null);
  protected readonly editingCampaign = signal<CampaignOut | null>(null);
  protected readonly editingCompetitor = signal<CompetitorOut | null>(null);
  protected readonly financerTypes = FINANCER_TYPES;
  protected readonly financers = signal<FinancerOut[]>([]);
  protected readonly editingFinancer = signal<FinancerOut | null>(null);

  protected readonly sourceForm = new FormGroup({
    code: new FormControl('', {
      nonNullable: true,
      validators: [Validators.required, Validators.pattern(/^[A-Za-z0-9_]+$/)],
    }),
    name: new FormControl('', {
      nonNullable: true,
      validators: Validators.required,
    }),
    sourceType: new FormControl<(typeof SOURCE_TYPES)[number]>('Other', {
      nonNullable: true,
    }),
    isActive: new FormControl(true, { nonNullable: true }),
  });
  protected readonly campaignForm = new FormGroup({
    name: new FormControl('', {
      nonNullable: true,
      validators: Validators.required,
    }),
    campaignType: new FormControl<(typeof CAMPAIGN_TYPES)[number]>('Other', {
      nonNullable: true,
    }),
    startDate: new FormControl<string | null>(null),
    endDate: new FormControl<string | null>(null),
    budget: new FormControl<number | null>(null, Validators.min(0)),
    isActive: new FormControl(true, { nonNullable: true }),
  });
  protected readonly competitorForm = new FormGroup({
    name: new FormControl('', {
      nonNullable: true,
      validators: Validators.required,
    }),
    notes: new FormControl<string | null>(null),
    isActive: new FormControl(true, { nonNullable: true }),
  });

  protected readonly financerForm = new FormGroup({
    code: new FormControl('', {
      nonNullable: true,
      validators: [Validators.required, Validators.pattern(/^[A-Za-z0-9_]+$/)],
    }),
    name: new FormControl('', {
      nonNullable: true,
      validators: Validators.required,
    }),
    financerType: new FormControl<(typeof FINANCER_TYPES)[number]>('Bank', {
      nonNullable: true,
    }),
    contactPerson: new FormControl<string | null>(null),
    phone: new FormControl<string | null>(null),
    email: new FormControl<string | null>(null),
    isEmpanelled: new FormControl(true, { nonNullable: true }),
    isActive: new FormControl(true, { nonNullable: true }),
  });

  constructor() {
    this.load();
  }

  private load(): void {
    this.api
      .call(listLeadSources, { includeInactive: true })
      .subscribe((r) => this.sources.set(r));
    this.api
      .call(listCampaigns, { includeInactive: true })
      .subscribe((r) => this.campaigns.set(r));
    this.api
      .call(listCompetitors, { includeInactive: true })
      .subscribe((r) => this.competitors.set(r));
    this.api
      .call(listFinancers, { includeInactive: true })
      .subscribe((r) => this.financers.set(r));
  }

  private done(): void {
    this.lookups.refresh();
    this.load();
  }

  // ------------------------------------------------------------ sources
  protected editSource(s: LeadSourceOut): void {
    this.editingSource.set(s);
    this.sourceForm.setValue({
      code: s.code,
      name: s.name,
      sourceType: s.sourceType,
      isActive: s.isActive,
    });
  }
  protected resetSource(): void {
    this.editingSource.set(null);
    this.sourceForm.reset({
      code: '',
      name: '',
      sourceType: 'Other',
      isActive: true,
    });
  }
  protected saveSource(): void {
    const body = this.sourceForm.getRawValue();
    const editing = this.editingSource();
    const request = editing
      ? this.api.call(
          updateLeadSource,
          { sourceId: editing.id, body },
          withRowVersion(editing.rowVersion),
        )
      : this.api.call(createLeadSource, { body });
    request.subscribe(() => {
      this.resetSource();
      this.done();
    });
  }

  // ------------------------------------------------------------ campaigns
  protected editCampaign(c: CampaignOut): void {
    this.editingCampaign.set(c);
    this.campaignForm.setValue({
      name: c.name,
      campaignType: c.campaignType,
      startDate: c.startDate,
      endDate: c.endDate,
      budget: c.budget === null ? null : Number(c.budget),
      isActive: c.isActive,
    });
  }
  protected resetCampaign(): void {
    this.editingCampaign.set(null);
    this.campaignForm.reset({
      name: '',
      campaignType: 'Other',
      startDate: null,
      endDate: null,
      budget: null,
      isActive: true,
    });
  }
  protected saveCampaign(): void {
    const v = this.campaignForm.getRawValue();
    const body = {
      ...v,
      startDate: v.startDate || null,
      endDate: v.endDate || null,
    };
    const editing = this.editingCampaign();
    const request = editing
      ? this.api.call(
          updateCampaign,
          { campaignId: editing.id, body },
          withRowVersion(editing.rowVersion),
        )
      : this.api.call(createCampaign, { body });
    request.subscribe(() => {
      this.resetCampaign();
      this.done();
    });
  }

  // ------------------------------------------------------------ competitors
  protected editCompetitor(c: CompetitorOut): void {
    this.editingCompetitor.set(c);
    this.competitorForm.setValue({
      name: c.name,
      notes: c.notes,
      isActive: c.isActive,
    });
  }
  protected resetCompetitor(): void {
    this.editingCompetitor.set(null);
    this.competitorForm.reset({ name: '', notes: null, isActive: true });
  }
  protected saveCompetitor(): void {
    const body = this.competitorForm.getRawValue();
    const editing = this.editingCompetitor();
    const request = editing
      ? this.api.call(
          updateCompetitor,
          { competitorId: editing.id, body },
          withRowVersion(editing.rowVersion),
        )
      : this.api.call(createCompetitor, { body });
    request.subscribe(() => {
      this.resetCompetitor();
      this.done();
    });
  }

  // ------------------------------------------------------------ financers
  protected editFinancer(f: FinancerOut): void {
    this.editingFinancer.set(f);
    this.financerForm.setValue({
      code: f.code,
      name: f.name,
      financerType: f.financerType,
      contactPerson: f.contactPerson,
      phone: f.phone,
      email: f.email,
      isEmpanelled: f.isEmpanelled,
      isActive: f.isActive,
    });
  }
  protected resetFinancer(): void {
    this.editingFinancer.set(null);
    this.financerForm.reset({
      code: '',
      name: '',
      financerType: 'Bank',
      contactPerson: null,
      phone: null,
      email: null,
      isEmpanelled: true,
      isActive: true,
    });
  }
  protected saveFinancer(): void {
    const v = this.financerForm.getRawValue();
    const body = {
      ...v,
      contactPerson: v.contactPerson || null,
      phone: v.phone || null,
      email: v.email || null,
    };
    const editing = this.editingFinancer();
    const request = editing
      ? this.api.call(
          updateFinancer,
          { financerId: editing.id, body },
          withRowVersion(editing.rowVersion),
        )
      : this.api.call(createFinancer, { body });
    request.subscribe(() => {
      this.resetFinancer();
      this.done();
    });
  }
}
