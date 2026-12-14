import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { TranslocoDirective } from '@jsverse/transloco'
import { InventoryService } from '@seed/api'
import { MaterialImports } from '@seed/materials'
import type { PropertyDocumentCategory, PropertyDocumentExtension } from 'app/modules/inventory/inventory.types'

// The file type of each extension SEED accepts for a property's documents
export const DOCUMENT_EXTENSIONS: Record<string, PropertyDocumentExtension> = {
  pdf: 'PDF',
  docx: 'DOCX',
  dxf: 'DXF',
  idf: 'IDF',
  osm: 'OSM',
}
// A feasibility report is a report to read
export const FEASIBILITY_REPORT_EXTENSIONS: PropertyDocumentExtension[] = ['PDF', 'DOCX']

export const documentExtension = (filename: string): PropertyDocumentExtension | undefined => {
  const dot = filename.lastIndexOf('.')
  return dot < 0 ? undefined : DOCUMENT_EXTENSIONS[filename.slice(dot + 1).toLowerCase()]
}

@Component({
  selector: 'seed-detail-document-upload',
  templateUrl: './document-upload.component.html',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [MaterialImports, TranslocoDirective],
})
export class DocumentUploadModalComponent {
  private _dialogRef = inject(MatDialogRef<DocumentUploadModalComponent>)
  private _inventoryService = inject(InventoryService)

  readonly categories: PropertyDocumentCategory[] = ['Other', 'Feasibility report']
  category = signal<PropertyDocumentCategory>('Other')
  file = signal<File | undefined>(undefined)
  data = inject(MAT_DIALOG_DATA) as { orgId: number; viewId: number }

  // A feasibility report can only be a PDF or a Word document
  accept(): string {
    const extensions = Object.entries(DOCUMENT_EXTENSIONS)
      .filter(([, type]) => this.category() === 'Other' || FEASIBILITY_REPORT_EXTENSIONS.includes(type))
      .map(([extension]) => `.${extension}`)
    return extensions.join(',')
  }

  // Why the chosen file can't be uploaded as the chosen category, or null
  problem(): string | null {
    const file = this.file()
    if (!file) return null
    const type = documentExtension(file.name)
    if (!type) return "This type of file can't be uploaded."
    if (this.category() === 'Feasibility report' && !FEASIBILITY_REPORT_EXTENSIONS.includes(type)) {
      return 'A feasibility report must be a PDF or Word (.docx) file.'
    }
    return null
  }

  onUpload() {
    const file = this.file()
    if (!file || this.problem()) return
    this._inventoryService
      .uploadPropertyDocument(this.data.orgId, this.data.viewId, file, documentExtension(file.name), this.category())
      .subscribe(() => {
        this.dismiss()
      })
  }

  onSelectFile(fileList: FileList | null) {
    if (fileList?.length) this.file.set(fileList[0])
  }

  dismiss() {
    this._dialogRef.close()
  }
}
