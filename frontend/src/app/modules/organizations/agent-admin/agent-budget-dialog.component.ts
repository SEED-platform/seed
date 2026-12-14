import { ChangeDetectionStrategy, Component, inject } from '@angular/core'
import { FormControl, ReactiveFormsModule, Validators } from '@angular/forms'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { TranslocoDirective } from '@jsverse/transloco'
import { MaterialImports } from '@seed/materials'

export type AgentBudgetDialogData = { name: string; budget: number | null }

/**
 * Sets the tokens an organization's agent may spend each calendar month. Closes with the new budget (null for no limit),
 * or with nothing when cancelled.
 */
@Component({
  selector: 'seed-organizations-agent-budget-dialog',
  template: `
    <ng-container *transloco="let t">
      <h2 mat-dialog-title>{{ t('Monthly token budget of {{name}}', { name: data.name }) }}</h2>
      <mat-dialog-content class="flex flex-col gap-2">
        <p class="text-sm text-secondary">
          {{ t('Owners are warned at 80%. At 100%, the agent refuses questions and reads without embeddings until next month.') }}
        </p>
        <mat-form-field subscriptSizing="dynamic">
          <mat-label>{{ t('Tokens per month') }}</mat-label>
          <input [formControl]="budget" [placeholder]="t('No limit')" matInput min="0" step="1000" type="number" />
          <mat-hint>{{ t('Leave empty for no limit.') }}</mat-hint>
        </mat-form-field>
      </mat-dialog-content>
      <mat-dialog-actions align="end">
        <button (click)="cancel()" mat-stroked-button type="button">{{ t('Cancel') }}</button>
        <button [disabled]="budget.invalid" (click)="save()" color="primary" mat-flat-button type="button">{{ t('Save') }}</button>
      </mat-dialog-actions>
    </ng-container>
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [MaterialImports, ReactiveFormsModule, TranslocoDirective],
})
export class AgentBudgetDialogComponent {
  private _dialogRef = inject(MatDialogRef<AgentBudgetDialogComponent, number | null>)
  readonly data = inject(MAT_DIALOG_DATA) as AgentBudgetDialogData
  readonly budget = new FormControl<number | null>(this.data.budget, [Validators.min(0), Validators.pattern(/^\d*$/)])

  save() {
    if (this.budget.invalid) return
    const value = this.budget.value
    this._dialogRef.close(value === null || (value as unknown) === '' ? null : Math.round(Number(value)))
  }

  cancel() {
    this._dialogRef.close()
  }
}
