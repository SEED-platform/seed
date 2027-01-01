import { AsyncPipe } from '@angular/common'
import { ChangeDetectionStrategy, Component, inject, type OnInit } from '@angular/core'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import { AgGridAngular } from 'ag-grid-angular'
import type { ColDef } from 'ag-grid-community'
import { AllCommunityModule, ModuleRegistry } from 'ag-grid-community'
import type { GroupMeter, MeterReadingDetail } from '@seed/api'
import { GroupsService } from '@seed/api'
import { ModalHeaderComponent } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import { ConfigService } from '@seed/services'

ModuleRegistry.registerModules([AllCommunityModule])

export type MeterReadingsDialogData = {
  orgId: number;
  meter: GroupMeter;
}

@Component({
  selector: 'seed-meter-readings-dialog',
  template: `
    <ng-container *transloco="let t">
      <seed-modal-header [title]="t('Readings: {{alias}}', { alias: data.meter.alias })" titleIcon="fa-solid:chart-line"></seed-modal-header>
      <mat-dialog-content class="flex min-h-64 flex-col gap-2">
        @if (loading) {
          <p class="text-secondary">{{ t('Loading readings...') }}</p>
        } @else if (readings.length === 0) {
          <p class="text-secondary">{{ t('No readings found for this meter.') }}</p>
        } @else {
          <p class="text-xs text-hint">
            {{ readings.length === 1 ? t('{{count}} reading', { count: readings.length }) : t('{{count}} readings', { count: readings.length }) }}
          </p>
          <div class="h-80">
            <ag-grid-angular
              class="h-full w-full"
              [theme]="gridTheme$ | async"
              [rowData]="readings"
              [columnDefs]="columnDefs"
              [defaultColDef]="defaultColDef"
            />
          </div>
        }
      </mat-dialog-content>
      <mat-dialog-actions>
        <button mat-stroked-button mat-dialog-close type="button">{{ t('Close') }}</button>
      </mat-dialog-actions>
    </ng-container>
  `,
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [AgGridAngular, AsyncPipe, MaterialImports, ModalHeaderComponent, TranslocoDirective],
})
export class MeterReadingsDialogComponent implements OnInit {
  private _configService = inject(ConfigService)
  private _groupsService = inject(GroupsService)
  private _transloco = inject(TranslocoService)
  dialogRef = inject(MatDialogRef<MeterReadingsDialogComponent>)
  data = inject<MeterReadingsDialogData>(MAT_DIALOG_DATA)
  gridTheme$ = this._configService.gridTheme$

  loading = true
  readings: MeterReadingDetail[] = []
  columnDefs: ColDef[] = [
    { headerName: this._transloco.translate('Start Time'), field: 'start_time', flex: 1 },
    { headerName: this._transloco.translate('End Time'), field: 'end_time', flex: 1 },
    { headerName: this._transloco.translate('Reading'), field: 'reading', flex: 1 },
    { headerName: this._transloco.translate('Unit'), field: 'source_unit', width: 100 },
  ]

  defaultColDef: ColDef = {
    sortable: true,
    filter: true,
    resizable: true,
  }

  ngOnInit() {
    this._groupsService.getMeterReadings(this.data.orgId, this.data.meter.id).subscribe({
      next: (readings) => {
        this.readings = readings
        this.loading = false
      },
      error: () => {
        this.readings = []
        this.loading = false
      },
    })
  }
}
