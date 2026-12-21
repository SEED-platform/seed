import { TestBed } from '@angular/core/testing'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { of } from 'rxjs'
import type { Mock } from 'vitest'
import { InventoryService } from '@seed/api'
import { DocumentUploadModalComponent } from './document-upload.component'

describe('DocumentUploadModalComponent', () => {
  let uploadPropertyDocument: Mock
  let component: DocumentUploadModalComponent

  // Browsers report an empty MIME type for unregistered extensions like .osm and .idf
  const select = (name: string, type = '') => {
    const file = new File(['data'], name, { type })
    component.onSelectFile([file] as unknown as FileList)
    return file
  }

  beforeEach(() => {
    uploadPropertyDocument = vi.fn().mockName('uploadPropertyDocument').mockReturnValue(of({}))
    TestBed.configureTestingModule({
      providers: [
        { provide: MAT_DIALOG_DATA, useValue: { orgId: 1, viewId: 2 } },
        { provide: MatDialogRef, useValue: { close: vi.fn() } },
        { provide: InventoryService, useValue: { uploadPropertyDocument } },
      ],
    })
    component = TestBed.runInInjectionContext(() => new DocumentUploadModalComponent())
  })

  it('accepts the extensions the server allows', () => {
    expect(component.accept).toBe('.pdf,.dxf,.idf,.osm')
  })

  it.each([
    ['model.osm', 'OSM'],
    ['model.IDF', 'IDF'],
    ['plan.dxf', 'DXF'],
    ['report.pdf', 'PDF'],
  ])('sends the file type for %s from its extension, even without a MIME type', (name, fileType) => {
    const file = select(name)

    component.onUpload()

    expect(component.invalidFile).toBe(false)
    expect(uploadPropertyDocument).toHaveBeenCalledExactlyOnceWith(1, 2, file, fileType)
  })

  it.each(['notes.txt', 'archive.osm.zip', 'pdf'])('rejects %s with an error instead of uploading it', (name) => {
    select('report.pdf', 'application/pdf')
    select(name, 'text/plain')

    component.onUpload()

    expect(component.invalidFile).toBe(true)
    expect(component.file).toBeUndefined()
    expect(uploadPropertyDocument).not.toHaveBeenCalled()
  })
})
