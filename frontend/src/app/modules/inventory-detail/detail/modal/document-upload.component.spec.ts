import { TestBed } from '@angular/core/testing'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { of } from 'rxjs'
import type { MockedObject } from 'vitest'
import { InventoryService } from '@seed/api'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { documentExtension, DocumentUploadModalComponent } from './document-upload.component'

const fileList = (...files: File[]) => files as unknown as FileList

describe('documentExtension', () => {
  it('gives the type of each accepted extension, whatever the case', () => {
    expect(documentExtension('study.DOCX')).toBe('DOCX')
    expect(documentExtension('audit.pdf')).toBe('PDF')
    expect(documentExtension('model.osm')).toBe('OSM')
    expect(documentExtension('notes.txt')).toBeUndefined()
    expect(documentExtension('pdf')).toBeUndefined()
  })
})

describe('DocumentUploadModalComponent', () => {
  let component: DocumentUploadModalComponent
  let inventoryService: MockedObject<InventoryService>
  let dialogRef: MockedObject<MatDialogRef<DocumentUploadModalComponent>>

  const docx = new File(['PK'], 'feasibility.docx', { type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' })
  const drawing = new File(['0'], 'plan.dxf', { type: '' })

  beforeEach(() => {
    inventoryService = {
      uploadPropertyDocument: vi.fn().mockName('InventoryService.uploadPropertyDocument'),
    } as unknown as MockedObject<InventoryService>
    inventoryService.uploadPropertyDocument.mockReturnValue(of({}))
    dialogRef = { close: vi.fn().mockName('MatDialogRef.close') } as unknown as MockedObject<MatDialogRef<DocumentUploadModalComponent>>
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        { provide: InventoryService, useValue: inventoryService },
        { provide: MAT_DIALOG_DATA, useValue: { orgId: 1, viewId: 7 } },
        { provide: MatDialogRef, useValue: dialogRef },
      ],
    })
    component = TestBed.runInInjectionContext(() => new DocumentUploadModalComponent())
  })

  it('uploads a feasibility report as a Word document', () => {
    component.category.set('Feasibility report')
    component.onSelectFile(fileList(docx))
    expect(component.problem()).toBeNull()

    component.onUpload()

    expect(inventoryService.uploadPropertyDocument).toHaveBeenCalledExactlyOnceWith(1, 7, docx, 'DOCX', 'Feasibility report')
    expect(dialogRef.close).toHaveBeenCalled()
  })

  it('offers only PDFs and Word documents for a feasibility report', () => {
    expect(component.accept()).toBe('.pdf,.docx,.dxf,.idf,.osm')
    component.category.set('Feasibility report')
    expect(component.accept()).toBe('.pdf,.docx')

    component.onSelectFile(fileList(drawing))
    expect(component.problem()).toBe('A feasibility report must be a PDF or Word (.docx) file.')
    component.onUpload()
    expect(inventoryService.uploadPropertyDocument).not.toHaveBeenCalled()

    component.category.set('Other')
    expect(component.problem()).toBeNull()
  })

  it('refuses a file of a type SEED does not keep', () => {
    component.onSelectFile(fileList(new File(['x'], 'notes.txt')))
    expect(component.problem()).toBe("This type of file can't be uploaded.")
  })
})
