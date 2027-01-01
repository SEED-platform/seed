import type { OnChanges, OnDestroy, OnInit, SimpleChanges } from '@angular/core'
import { ChangeDetectionStrategy, Component, DOCUMENT, EventEmitter, inject, Input, Output, ViewChild } from '@angular/core'
import type { MatDialogRef } from '@angular/material/dialog'
import { MatDialog } from '@angular/material/dialog'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import type { GridApi } from 'ag-grid-community'
import { filter, Subject, switchMap, takeUntil, tap } from 'rxjs'
import type { Cycle, Organization } from '@seed/api'
import { AuditTemplateService, ConfigService, InventoryService, OrganizationService } from '@seed/api'
import { DeleteModalComponent, MODAL_WIDTH, SelectActionComponent } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { ModalComponent } from 'app/modules/column-list-profile/modal/modal.component'
import { DQCStartModalComponent } from 'app/modules/data-quality'
import {
  AliChangeModalComponent,
  AnalysisRunModalComponent,
  ExportModalComponent,
  GroupsModalComponent,
  LabelsModalComponent,
  UbidModalComponent,
} from 'app/modules/inventory/actions'
import type { InventoryType, Profile } from '../../../inventory'
import {
  AuditTemplateExportModalComponent,
  AuditTemplateImportModalComponent,
  CopyToCycleModalComponent,
  EmailModalComponent,
  FempExportModalComponent,
  GeocodeModalComponent,
  MergeModalComponent,
  RefreshMetadataModalComponent,
  UbidCompareComponent,
  UbidDecodeComponent,
  UpdateDerivedDataComponent,
} from '../actions'

@Component({
  selector: 'seed-inventory-grid-actions',
  templateUrl: './actions.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [MaterialImports, SelectActionComponent, TranslocoDirective],
})
export class ActionsComponent implements OnDestroy, OnChanges, OnInit {
  @Input() cycleId: number
  @Input() cycles: Cycle[] = []
  @Input() gridApi: GridApi
  @Input() groupMode = false
  @Input() inventory: Record<string, unknown>[]
  @Input() orgId: number
  @Input() profile: Profile
  @Input() profiles: Profile[]
  @Input() selectedStateIds: number[]
  @Input() selectedViewIds: number[]
  @Input() showAccessLevelInstances = true
  @Input() type: InventoryType
  @Output() refreshInventory = new EventEmitter<number | null>()
  @Output() selectedAll = new EventEmitter<void>()
  @Output() toggleAccessLevels = new EventEmitter<void>()
  @ViewChild(SelectActionComponent) private _selectAction: SelectActionComponent
  private _auditTemplateService = inject(AuditTemplateService)
  private _configService = inject(ConfigService)
  private _document = inject(DOCUMENT)
  private _inventoryService = inject(InventoryService)
  private _organizationService = inject(OrganizationService)
  private _dialog = inject(MatDialog)
  private _snackBar = inject(SnackBarService)
  private _transloco = inject(TranslocoService)
  private readonly _unsubscribeAll$ = new Subject<void>()
  hasSelection: boolean
  organization: Organization | null = null
  salesforceDeploymentEnabled = false

  // The levels below the organization's root, which the list shows as columns that can be hidden
  get hasAccessLevels(): boolean {
    return (this.organization?.access_level_names?.length ?? 0) > 1
  }

  // The property-level Salesforce integration, not Building Benchmarking (bb_salesforce_enabled), which is for the portfolio summary
  get showSalesforceUpdate(): boolean {
    return (
      !this.groupMode && this.type === 'properties' && this.salesforceDeploymentEnabled && this.organization?.salesforce_enabled === true
    )
  }

  get canEmailSelection(): boolean {
    return this.hasSelection && this.selectedStateIds.length === this.selectedViewIds.length
  }

  ngOnInit(): void {
    this._organizationService.currentOrganization$.pipe(takeUntil(this._unsubscribeAll$)).subscribe((org) => {
      this.organization = org
    })
    this._configService.config$.pipe(takeUntil(this._unsubscribeAll$)).subscribe(({ integrations }) => {
      this.salesforceDeploymentEnabled = integrations.salesforce
    })
  }

  baseData() {
    return {
      orgId: this.orgId,
      type: this.type,
      viewIds: this.selectedViewIds,
    }
  }

  ngOnChanges(changes: SimpleChanges): void {
    if (changes.selectedViewIds) {
      this.hasSelection = this.selectedViewIds.length > 0
    }
  }

  openAuditTemplateExportModal() {
    const dialogRef = this._dialog.open(AuditTemplateExportModalComponent, {
      width: MODAL_WIDTH.md,
      data: { orgId: this.orgId, viewIds: this.selectedViewIds },
    })
    this.afterClosed(dialogRef)
  }

  openAuditTemplateImportModal() {
    const dialogRef = this._dialog.open(AuditTemplateImportModalComponent, {
      width: MODAL_WIDTH.md,
      disableClose: true,
      data: { orgId: this.orgId, viewIds: this.selectedViewIds, org: this.organization, cycles: this.cycles },
    })
    this.afterClosed(dialogRef)
  }

  updateSalesforce() {
    this._inventoryService
      .updateSalesforce(this.orgId, this.selectedViewIds)
      .pipe(takeUntil(this._unsubscribeAll$))
      .subscribe((result) => {
        if (result.status === 'success') {
          this._snackBar.success(result.message || this._transloco.translate('Salesforce updated successfully.'))
          this.refreshInventory.emit(null)
        } else {
          this._snackBar.alert(result.message || this._transloco.translate('Error updating Salesforce.'))
        }
      })
  }

  // The parent fetches every matching id so filters, labels, and groups are respected
  selectAll() {
    this.selectedAll.emit()
  }

  deselectAll() {
    this.gridApi.deselectAll()
  }

  deleteStates = () => {
    const count = this.selectedViewIds.length
    const [one, many] = this.type === 'taxlots' ? ['{{count}} Tax Lot', '{{count}} Tax Lots'] : ['{{count}} Property', '{{count}} Properties']
    const model = this._transloco.translate(count === 1 ? one : many, { count })
    const dialogRef = this._dialog.open(DeleteModalComponent, {
      width: MODAL_WIDTH.md,
      data: { model, instance: '' },
    })

    dialogRef
      .afterClosed()
      .pipe(
        takeUntil(this._unsubscribeAll$),
        tap(() => {
          this._restoreFocus()
        }),
        filter(Boolean),
        switchMap(() => {
          return this.type === 'taxlots'
            ? this._inventoryService.deleteTaxlotStates({ orgId: this.orgId, viewIds: this.selectedViewIds })
            : this._inventoryService.deletePropertyStates({ orgId: this.orgId, viewIds: this.selectedViewIds })
        }),
        tap(() => {
          this.refreshInventory.emit()
        }),
      )
      .subscribe()
  }

  openExportModal() {
    const dialogRef = this._dialog.open(ExportModalComponent, {
      width: MODAL_WIDTH.md,
      data: { ...this.baseData(), profileId: this.profile?.id || null },
    })
    this.afterClosed(dialogRef)
  }

  openMergeModal() {
    const dialogRef = this._dialog.open(MergeModalComponent, {
      width: MODAL_WIDTH.lg,
      data: { ...this.baseData(), cycleId: this.cycleId, profileId: this.profile?.id || null },
    })
    this.afterClosed(dialogRef)
  }

  openCopyToCycleModal() {
    const dialogRef = this._dialog.open(CopyToCycleModalComponent, {
      width: MODAL_WIDTH.md,
      data: { ...this.baseData(), cycles: this.cycles, profiles: this.profiles, currentCycleId: this.cycleId },
    })
    this.afterClosed(dialogRef)
  }

  openShowPopulatedColumnsModal() {
    const dialogRef = this._dialog.open(ModalComponent, {
      width: MODAL_WIDTH.md,
      data: {
        columns: [],
        cycleId: this.cycleId,
        inventoryType: this.type,
        location: 'List View Profile',
        mode: 'populate',
        orgId: this.orgId,
        profile: this.profile,
        profiles: this.profiles,
        type: this.type === 'taxlots' ? 'Tax Lot' : 'Property',
      },
    })

    this.afterClosed(dialogRef)
  }

  openAliChangeModal() {
    const dialogRef = this._dialog.open(AliChangeModalComponent, {
      width: MODAL_WIDTH.md,
      data: this.baseData(),
    })
    this.afterClosed(dialogRef)
  }

  openAnalysisRunModal() {
    const dialogRef = this._dialog.open(AnalysisRunModalComponent, {
      width: MODAL_WIDTH.md,
      data: this.baseData(),
    })
    this.afterClosed(dialogRef)
  }

  openDataQualityCheck() {
    const dialogRef = this._dialog.open(DQCStartModalComponent, {
      width: MODAL_WIDTH.md,
      disableClose: true,
      data: this.baseData(),
    })
    this.afterClosed(dialogRef)
  }

  openDerivedDataUpdateModal() {
    const dialogRef = this._dialog.open(UpdateDerivedDataComponent, {
      width: MODAL_WIDTH.md,
      data: this.baseData(),
    })
    this.afterClosed(dialogRef)
  }

  openGroupsModal() {
    const dialogRef = this._dialog.open(GroupsModalComponent, {
      width: MODAL_WIDTH.lg,
      data: this.baseData(),
    })
    this.afterClosed(dialogRef)
  }

  openLabelsModal() {
    const dialogRef = this._dialog.open(LabelsModalComponent, {
      width: MODAL_WIDTH.lg,
      data: this.baseData(),
    })
    this.afterClosed(dialogRef)
  }

  openRefreshMetadataModal() {
    const dialogRef = this._dialog.open(RefreshMetadataModalComponent, {
      width: MODAL_WIDTH.md,
      data: this.baseData(),
    })
    this.afterClosed(dialogRef)
  }

  openEmailModal() {
    if (!this.canEmailSelection) return

    const dialogRef = this._dialog.open(EmailModalComponent, {
      width: MODAL_WIDTH.md,
      data: {
        orgId: this.orgId,
        stateIds: this.selectedStateIds,
        type: this.type,
      },
    })
    this.afterClosed(dialogRef)
  }

  openFempExportModal() {
    const dialogRef = this._dialog.open(FempExportModalComponent, {
      width: MODAL_WIDTH.md,
      data: this.baseData(),
    })
    this.afterClosed(dialogRef)
  }

  openGeocodeModal() {
    const dialogRef = this._dialog.open(GeocodeModalComponent, {
      width: MODAL_WIDTH.md,
      data: this.baseData(),
    })
    this.afterClosed(dialogRef)
  }

  openUbidModal() {
    const dialogRef = this._dialog.open(UbidModalComponent, {
      width: MODAL_WIDTH.md,
      data: this.baseData(),
    })
    this.afterClosed(dialogRef)
  }

  openUbidCompareModal() {
    const dialogRef = this._dialog.open(UbidCompareComponent, {
      width: MODAL_WIDTH.md,
      data: this.baseData(),
    })
    this.afterClosed(dialogRef)
  }

  openUbidDecodeModal() {
    const dialogRef = this._dialog.open(UbidDecodeComponent, {
      width: MODAL_WIDTH.md,
      data: this.baseData(),
    })
    this.afterClosed(dialogRef)
  }

  afterClosed(dialogRef: MatDialogRef<unknown>) {
    dialogRef
      .afterClosed()
      .pipe(
        tap(() => {
          this._restoreFocus()
        }),
        filter(Boolean),
        tap((result) => {
          this.refreshInventory.emit(typeof result === 'number' ? result : null)
        }),
      )
      .subscribe()
  }

  ngOnDestroy(): void {
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }

  // The menu item that opened a dialog is gone once the dialog closes, so send focus back to the menu's trigger
  private _restoreFocus() {
    if (this._document.activeElement === this._document.body) {
      this._selectAction.focus()
    }
  }
}
