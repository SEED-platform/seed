import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { TranslocoDirective } from '@jsverse/transloco'
import { InventoryService } from '@seed/api'
import { AlertComponent, ModalHeaderComponent } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import type { PropertyDocumentCategory, PropertyDocumentExtension } from 'app/modules/inventory/inventory.types'

// The file type of each extension SEED keeps for a property's documents
export const DOCUMENT_EXTENSIONS: Record<string, PropertyDocumentExtension> = {
  pdf: 'PDF',
  docx: 'DOCX',
  dxf: 'DXF',
  idf: 'IDF',
  osm: 'OSM',
  xml: 'XML',
  txt: 'TXT',
  md: 'MD',
}

// What a document can be, in the order they are offered, and the files each takes: keep all four, with these names and extensions
export const DOCUMENT_CATEGORIES: { category: PropertyDocumentCategory; extensions: string[] }[] = [
  { category: 'Building energy model', extensions: ['idf', 'osm'] },
  { category: 'Feasibility Report', extensions: ['docx', 'pdf'] },
  { category: 'Audit Report', extensions: ['xml', 'pdf', 'docx'] },
  { category: 'Other', extensions: ['txt', 'md', 'docx', 'pdf'] },
]

export const extensionOf = (filename: string): string => {
  const dot = filename.lastIndexOf('.')
  return dot < 0 ? '' : filename.slice(dot + 1).toLowerCase()
}

export const documentExtension = (filename: string): PropertyDocumentExtension | undefined => DOCUMENT_EXTENSIONS[extensionOf(filename)]

// A message for the user, which the template translates, and what fills its blanks
export type DocumentProblem = { message: string; params?: Record<string, string> }

@Component({
  selector: 'seed-detail-document-upload',
  templateUrl: './document-upload.component.html',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [AlertComponent, MaterialImports, ModalHeaderComponent, TranslocoDirective],
})
export class DocumentUploadModalComponent {
  private _dialogRef = inject(MatDialogRef<DocumentUploadModalComponent>)
  private _inventoryService = inject(InventoryService)

  readonly categories = DOCUMENT_CATEGORIES.map(({ category }) => category)
  category = signal<PropertyDocumentCategory>('Other')
  file = signal<File | undefined>(undefined)
  data = inject(MAT_DIALOG_DATA) as { orgId: number; viewId: number }

  // The extensions of the files that the chosen kind of document takes
  extensions(): string[] {
    return DOCUMENT_CATEGORIES.find(({ category }) => category === this.category())?.extensions ?? []
  }

  // For the file picker
  accept(): string {
    return this.extensions()
      .map((extension) => `.${extension}`)
      .join(',')
  }

  // For the user
  accepted(): string {
    return this.extensions()
      .map((extension) => `.${extension}`)
      .join(', ')
  }

  // Why the chosen file can't be uploaded as the chosen kind of document, or null
  problem(): DocumentProblem | null {
    const file = this.file()
    if (!file) return null
    if (!documentExtension(file.name)) return { message: "This type of file can't be uploaded." }
    if (!this.extensions().includes(extensionOf(file.name))) {
      return { message: '{{category}} files must be {{types}}.', params: { category: this.category(), types: this.accepted() } }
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
