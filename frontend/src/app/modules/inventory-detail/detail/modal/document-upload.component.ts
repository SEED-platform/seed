import { ChangeDetectionStrategy, Component, inject } from '@angular/core'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { TranslocoDirective } from '@jsverse/transloco'
import { InventoryService } from '@seed/api'
import { AlertComponent, ModalHeaderComponent } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import type { PropertyDocumentExtension } from 'app/modules/inventory/inventory.types'

@Component({
  selector: 'seed-detail-document-upload',
  templateUrl: './document-upload.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [AlertComponent, MaterialImports, ModalHeaderComponent, TranslocoDirective],
})
export class DocumentUploadModalComponent {
  private _dialogRef = inject(MatDialogRef<DocumentUploadModalComponent>)
  private _inventoryService = inject(InventoryService)
  // Browsers report an empty MIME type for .osm, .idf, and often .dxf files, so the server and this picker go by extension
  readonly fileTypes: PropertyDocumentExtension[] = ['PDF', 'DXF', 'IDF', 'OSM']
  readonly accept = this.fileTypes.map((type) => `.${type.toLowerCase()}`).join(',')
  file?: File
  fileType?: PropertyDocumentExtension
  invalidFile = false

  data = inject(MAT_DIALOG_DATA) as { orgId: number; viewId: number }

  onUpload() {
    if (!this.file || !this.fileType) return
    this._inventoryService.uploadPropertyDocument(this.data.orgId, this.data.viewId, this.file, this.fileType).subscribe(() => {
      this.dismiss()
    })
  }

  onSelectFile(fileList: FileList) {
    if (fileList.length === 0) {
      return
    }

    const [file] = fileList
    const extension = file.name.includes('.') ? file.name.split('.').pop().toUpperCase() : ''
    this.fileType = this.fileTypes.find((type) => type === extension)
    this.file = this.fileType ? file : undefined
    this.invalidFile = !this.fileType
  }

  dismiss() {
    this._dialogRef.close()
  }
}
