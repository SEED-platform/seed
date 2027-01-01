import { CommonModule } from '@angular/common'
import type { OnChanges, OnDestroy, OnInit, SimpleChanges } from '@angular/core'
import { ChangeDetectionStrategy, Component, EventEmitter, inject, Input, Output } from '@angular/core'
import { FormsModule } from '@angular/forms'
import type { MatDialogRef } from '@angular/material/dialog'
import { MatDialog } from '@angular/material/dialog'
import { MatTableDataSource } from '@angular/material/table'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import { combineLatest, filter, Subject, switchMap, takeUntil, tap } from 'rxjs'
import type { Rule } from '@seed/api'
import { DataQualityService, LabelService, OrganizationService } from '@seed/api'
import { ActionButtonComponent, DeleteModalComponent, LabelComponent, MODAL_WIDTH } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import { DataQualityUtils } from '../data-quality.utils'
import { FormModalComponent } from './modal/form-modal.component'

@Component({
  selector: 'seed-data-quality-goal-table',
  templateUrl: './goal-table.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [ActionButtonComponent, CommonModule, FormsModule, LabelComponent, MaterialImports, TranslocoDirective],
})
export class DataQualityGoalTableComponent implements OnChanges, OnDestroy, OnInit {
  @Input() currentRules: Rule[]
  @Output() getRules = new EventEmitter<void>()
  private _organizationService = inject(OrganizationService)
  private _dataQualityService = inject(DataQualityService)
  private _labelsService = inject(LabelService)
  private _dialog = inject(MatDialog)
  private _transloco = inject(TranslocoService)
  private readonly _unsubscribeAll$ = new Subject<void>()
  private _orgId: number
  rulesDataSource = new MatTableDataSource<Rule>([])
  rulesColumns = ['enabled', 'dataType', 'severity', 'criteria', 'label', 'actions']
  labelLookup = {}
  severityLookup = {
    0: { name: 'Error', class: 'bg-red-200 border rounded-sm border-red-900 text-red-900' },
    1: { name: 'Warning', class: 'bg-amber-200 border rounded-sm border-amber-900 text-amber-900' },
    2: { name: 'Valid', class: 'bg-green-200 border rounded-sm border-green-900 text-green-900' },
  }
  dataTypeLookup = { 0: 'Number', 1: 'Text', 2: 'Date', 3: 'Year', 4: 'Area', 5: 'EUI' }

  ngOnChanges(changes: SimpleChanges): void {
    if (changes.currentRules) {
      this.rulesDataSource.data = this.currentRules
    }
  }
  ngOnInit() {
    combineLatest([this._organizationService.currentOrganization$, this._labelsService.labels$])
      .pipe(takeUntil(this._unsubscribeAll$))
      .subscribe(([organization, labels]) => {
        this._orgId = organization.id
        for (const label of labels) {
          this.labelLookup[label.id] = label
        }
      })
  }
  ngOnDestroy(): void {
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }

  getCriteria(rule: Rule) {
    return DataQualityUtils.getCriteria(rule, this._transloco)
  }

  editRule(rule: Rule) {
    const tableName = 'Goal'
    const dialogRef: MatDialogRef<FormModalComponent, boolean> = this._dialog.open(FormModalComponent, {
      width: MODAL_WIDTH.lg,
      data: { rule, orgId: this._orgId, tableName, currentRules: this.currentRules },
    })
    dialogRef
      .afterClosed()
      .pipe(
        takeUntil(this._unsubscribeAll$),
        tap(() => {
          this.getRules.emit()
        }),
      )
      .subscribe()
  }

  deleteRule(rule: Rule) {
    const displayName = `${this._transloco.translate(this.dataTypeLookup[rule.data_type])} ${this.getCriteria(rule)}`
    const dialogRef: MatDialogRef<DeleteModalComponent, boolean> = this._dialog.open(DeleteModalComponent, {
      width: MODAL_WIDTH.md,
      data: { model: this._transloco.translate('Rule'), instance: displayName },
    })

    dialogRef
      .afterClosed()
      .pipe(
        takeUntil(this._unsubscribeAll$),
        filter(Boolean),
        switchMap(() => this._dataQualityService.deleteRule({ id: rule.id, orgId: this._orgId })),
        tap(() => {
          this.getRules.emit()
        }),
      )
      .subscribe()
  }

  // Accessible name for the rule's on/off switch, so screen readers say which rule it controls
  toggleLabel(rule: Rule): string {
    const dataType = this._transloco.translate(this.dataTypeLookup[rule.data_type])
    return `${this._transloco.translate('Enable rule')}: ${dataType} ${this.getCriteria(rule)}`
  }

  toggleEnable(rule: Rule) {
    this._dataQualityService.putRule({ rule, id: rule.id, orgId: this._orgId }).subscribe()
  }

  trackByFn(index: number) {
    return index
  }
}
