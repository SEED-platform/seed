import { ChangeDetectionStrategy, Component, inject } from '@angular/core'
import { FormsModule } from '@angular/forms'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import { GroupsService } from '@seed/api'
import { ModalHeaderComponent } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import type { ServiceDialogData } from '../dialog-types'

@Component({
  selector: 'seed-service-dialog',
  templateUrl: './service-dialog.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [FormsModule, MaterialImports, ModalHeaderComponent, TranslocoDirective],
})
export class ServiceDialogComponent {
  private _data = inject(MAT_DIALOG_DATA) as ServiceDialogData
  private _dialogRef = inject(MatDialogRef<ServiceDialogComponent>)
  private _groupsService = inject(GroupsService)
  private _transloco = inject(TranslocoService)

  action = this._data.action
  systemName = this._data.systemName
  serviceName = this._data.service?.name ?? ''
  emissionFactor: number | null = this._data.service?.emission_factor ?? null
  submitted = false

  // Bound to the header's close button
  dismiss = () => {
    if (!this.submitted) this._dialogRef.close(false)
  }

  get title(): string {
    const params = { systemName: this.systemName }
    if (this.action === 'create') return this._transloco.translate('Create Service for {{systemName}}', params)
    return this._transloco.translate('Edit Service for {{systemName}}', params)
  }

  get isValid(): boolean {
    return this.serviceName.trim().length > 0
  }

  save() {
    if (this.submitted) return
    this.submitted = true

    const payload = {
      name: this.serviceName.trim(),
      emission_factor: this.emissionFactor,
      system_id: this._data.systemId,
    }

    const serviceId = this._data.service?.id
    const obs
      = this.action === 'create'
        ? this._groupsService.createService(this._data.orgId, this._data.groupId, this._data.systemId, payload)
        : this._groupsService.updateService(this._data.orgId, this._data.groupId, this._data.systemId, serviceId, payload)

    obs.subscribe({
      next: () => {
        this._dialogRef.close(true)
      },
      error: () => {
        this.submitted = false
      },
    })
  }
}
