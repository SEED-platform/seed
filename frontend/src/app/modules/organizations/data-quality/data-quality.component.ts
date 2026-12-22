import type { OnDestroy, OnInit } from '@angular/core'
import { ChangeDetectionStrategy, Component, inject } from '@angular/core'
import { FormsModule } from '@angular/forms'
import { MatDialog } from '@angular/material/dialog'
import { ActivatedRoute, Router } from '@angular/router'
import { TranslocoService } from '@jsverse/transloco'
import { combineLatest, filter, finalize, map, Subject, switchMap, takeUntil, tap } from 'rxjs'
import type { Rule } from '@seed/api'
import { ColumnService, DataQualityService, OrganizationService } from '@seed/api'
import { InventoryTabComponent, MODAL_WIDTH, PageComponent, TableContainerComponent } from '@seed/components'
import { SharedImports } from '@seed/directives'
import { MaterialImports } from '@seed/materials'
import { ConfirmationService } from '@seed/services'
import { naturalSort } from '@seed/utils'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import type { InventoryTypeGoal } from 'app/modules/inventory/inventory.types'
import { DataQualityGoalTableComponent } from './goal/goal-table.component'
import { DataQualityInventoryTableComponent } from './inventory/inventory-table.component'
import { FormModalComponent } from './inventory/modal/form-modal.component'

@Component({
  selector: 'seed-organizations-data-quality',
  templateUrl: './data-quality.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [
    DataQualityGoalTableComponent,
    DataQualityInventoryTableComponent,
    FormsModule,
    InventoryTabComponent,
    MaterialImports,
    PageComponent,
    SharedImports,
    TableContainerComponent,
  ],
})
export class DataQualityComponent implements OnDestroy, OnInit {
  private _route = inject(ActivatedRoute)
  private _router = inject(Router)
  private _organizationService = inject(OrganizationService)
  private _dataQualityService = inject(DataQualityService)
  private _columnService = inject(ColumnService)
  private _confirmationService = inject(ConfirmationService)
  private _dialog = inject(MatDialog)
  private _snackBar = inject(SnackBarService)
  private _transloco = inject(TranslocoService)
  readonly tabs: InventoryTypeGoal[] = ['properties', 'taxlots', 'goal']
  private readonly _unsubscribeAll$ = new Subject<void>()
  private _orgId: number
  private _propertyRules: Rule[]
  private _taxlotRules: Rule[]
  private _goalRules: Rule[]
  rules: Rule[]
  currentRules: Rule[]
  updatingRules = false
  type = this._route.snapshot.paramMap.get('type') as InventoryTypeGoal

  ngOnInit(): void {
    combineLatest([
      this._organizationService.currentOrganization$,
      this._dataQualityService.rules$.pipe(map((rules) => rules.sort((a, b) => naturalSort(a.field, b.field)))),
    ])
      .pipe(takeUntil(this._unsubscribeAll$))
      .subscribe(([organization, rules]) => {
        this._orgId = organization.id
        this.rules = rules
        this.setRules()
      })
  }

  get config() {
    // remove create rule button if on the goal tab
    return {
      title: 'Data Quality',
      titleIcon: 'fa-solid:flag',
      action: this.resetRules,
      actionIcon: 'fa-solid:rotate-left',
      actionText: 'Reset All Rules',
      ...(this.type !== 'goal' && {
        action2: this.createRule,
        action2Icon: 'fa-solid:plus',
        action2Text: 'Create Rule',
      }),
    }
  }

  get allRulesEnabled(): boolean {
    return this.currentRules?.length > 0 && this.currentRules.every((rule) => rule.enabled)
  }

  get allRulesDisabled(): boolean {
    return !this.currentRules?.some((rule) => rule.enabled)
  }

  getRules() {
    this._dataQualityService.getRules(this._orgId).subscribe()
  }

  setRules() {
    this._propertyRules = this.rules.filter((rule) => rule.table_name === 'PropertyState')
    this._taxlotRules = this.rules.filter((rule) => rule.table_name === 'TaxLotState')
    this._goalRules = this.rules.filter((rule) => rule.table_name === 'Goal')
    const typeLookup = { properties: this._propertyRules, taxlots: this._taxlotRules, goal: this._goalRules }
    this.currentRules = typeLookup[this.type]
  }

  async toggleInventoryType(type: InventoryTypeGoal) {
    if (type !== this.type) {
      const newRoute = `/organizations/data-quality/${type}`
      await this._router.navigateByUrl(newRoute, { skipLocationChange: false })
      this.type = type
      this.setRules()
    }
  }

  setAllRulesEnabled(enabled: boolean) {
    this.updatingRules = true
    this._dataQualityService
      .setRulesEnabled({ orgId: this._orgId, rules: this.currentRules, enabled })
      .pipe(
        tap(() => {
          this._snackBar.success(this._transloco.translate(enabled ? 'All rules enabled' : 'All rules disabled'))
        }),
        finalize(() => {
          this.updatingRules = false
          this.getRules()
        }),
      )
      .subscribe()
  }

  resetRules = () => {
    this._confirmationService
      .open({
        title: this._transloco.translate('Reset All Rules'),
        message: this._transloco.translate('Are you sure you want to reset all data quality rules? This action cannot be undone.'),
        actions: { confirm: { label: this._transloco.translate('Reset') } },
      })
      .afterClosed()
      .pipe(
        filter((result) => result === 'confirmed'),
        switchMap(() => this._dataQualityService.resetRules(this._orgId)),
      )
      .subscribe(() => {
        this.getRules()
      })
  }

  createRule = () => {
    const columns$ = this.type === 'properties' ? this._columnService.propertyColumns$ : this._columnService.taxLotColumns$
    const tableName = this.type === 'properties' ? 'PropertyState' : 'TaxLotState'
    const dialogRef = this._dialog.open(FormModalComponent, {
      width: MODAL_WIDTH.lg,
      data: { rule: null, orgId: this._orgId, columns$, tableName, currentRules: this.currentRules },
    })

    dialogRef
      .afterClosed()
      .pipe(
        takeUntil(this._unsubscribeAll$),
        tap(() => {
          this.getRules()
        }),
      )
      .subscribe()
  }

  ngOnDestroy(): void {
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }
}
