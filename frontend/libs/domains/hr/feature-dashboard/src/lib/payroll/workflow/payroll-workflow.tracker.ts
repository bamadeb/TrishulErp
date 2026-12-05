import { DatePipe } from '@angular/common';
import { ChangeDetectionStrategy, Component, effect, inject, input, signal } from '@angular/core';
import { Subscription } from 'rxjs';
import { MatIcon } from '@angular/material/icon';
import { RouterLink } from '@angular/router';
import { PayrollRunsApi, PayrollWorkflow } from '@trishul/hr-data-access';
import { PayrollMonthStore } from './payroll-month.store';

/** The eight payroll steps. Status comes from one backend workflow for the selected month. */
@Component({
  selector: 'trishul-payroll-workflow',
  imports: [DatePipe, MatIcon, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './payroll-workflow.tracker.html',
  styleUrl: './payroll-workflow.tracker.scss',
})
export class PayrollWorkflowTracker {
  readonly month = input.required<string>();
  private readonly api = inject(PayrollRunsApi);
  private readonly months = inject(PayrollMonthStore);
  protected readonly workflow = signal<PayrollWorkflow | null>(null);
  private request?: Subscription;

  constructor() {
    effect(() => {
      const month = this.month();
      this.months.revision();
      this.request?.unsubscribe();
      this.request = this.api.workflow(`${month}-01`).subscribe({
        next: (workflow) => {
          if (this.month() === month) this.workflow.set(workflow);
        },
        error: () => {
          if (this.month() === month) this.workflow.set(null);
        },
      });
    });
  }
}
