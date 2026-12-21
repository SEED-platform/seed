import { TestBed } from '@angular/core/testing'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { of } from 'rxjs'
import type { MockedObject } from 'vitest'
import { InventoryService } from '@seed/api'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { DOCUMENT_CATEGORIES, documentExtension, DocumentUploadModalComponent } from './document-upload.component'

const fileList = (...files: File[]) => files as unknown as FileList

describe('documentExtension', () => {
  it('gives the type of each extension that SEED keeps, whatever the case', () => {
    expect(documentExtension('study.DOCX')).toBe('DOCX')
    expect(documentExtension('audit.pdf')).toBe('PDF')
    expect(documentExtension('model.osm')).toBe('OSM')
    expect(documentExtension('model.idf')).toBe('IDF')
    expect(documentExtension('audit.xml')).toBe('XML')
    expect(documentExtension('notes.txt')).toBe('TXT')
    expect(documentExtension('notes.md')).toBe('MD')
    expect(documentExtension('plan.dxf')).toBe('DXF')
    expect(documentExtension('table.csv')).toBeUndefined()
    expect(documentExtension('pdf')).toBeUndefined()
  })
})

describe('the kinds of document', () => {
  it('are the four that people asked for, with the files each takes', () => {
    // Keep every one of these, with these names and extensions
    expect(DOCUMENT_CATEGORIES).toEqual([
      { category: 'Building energy model', extensions: ['idf', 'osm'] },
      { category: 'Feasibility Report', extensions: ['docx', 'pdf'] },
      { category: 'Audit Report', extensions: ['xml', 'pdf', 'docx'] },
      { category: 'Other', extensions: ['txt', 'md', 'docx', 'pdf'] },
    ])
  })
})

describe('DocumentUploadModalComponent', () => {
  let component: DocumentUploadModalComponent
  let inventoryService: MockedObject<InventoryService>
  let dialogRef: MockedObject<MatDialogRef<DocumentUploadModalComponent>>

  const file = (name: string) => new File(['x'], name, { type: '' })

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

  it('offers the four kinds of document in order', () => {
    expect(component.categories).toEqual(['Building energy model', 'Feasibility Report', 'Audit Report', 'Other'])
    expect(component.category()).toBe('Other')
  })

  it('offers only the files that the chosen kind of document takes', () => {
    const offered = {
      'Building energy model': ['.idf,.osm', '.idf, .osm'],
      'Feasibility Report': ['.docx,.pdf', '.docx, .pdf'],
      'Audit Report': ['.xml,.pdf,.docx', '.xml, .pdf, .docx'],
      Other: ['.txt,.md,.docx,.pdf', '.txt, .md, .docx, .pdf'],
    } as const
    for (const [category, [accept, accepted]] of Object.entries(offered)) {
      component.category.set(category as keyof typeof offered)
      expect([component.accept(), component.accepted()]).toEqual([accept, accepted])
    }
  })

  it('uploads each kind of document with the type of its file and the kind', () => {
    const uploads = [
      ['Building energy model', 'house.osm', 'OSM'],
      ['Feasibility Report', 'feasibility.docx', 'DOCX'],
      ['Audit Report', 'audit.xml', 'XML'],
      ['Other', 'notes.md', 'MD'],
    ] as const
    for (const [category, name, type] of uploads) {
      const chosen = file(name)
      component.category.set(category)
      component.onSelectFile(fileList(chosen))
      expect(component.problem()).toBeNull()

      component.onUpload()

      expect(inventoryService.uploadPropertyDocument).toHaveBeenLastCalledWith(1, 7, chosen, type, category)
    }
    expect(dialogRef.close).toHaveBeenCalledTimes(uploads.length)
  })

  it('refuses a file that the chosen kind of document does not take, and says which it takes', () => {
    component.category.set('Feasibility Report')
    component.onSelectFile(fileList(file('house.osm')))
    expect(component.problem()).toEqual({
      message: '{{category}} files must be {{types}}.',
      params: { category: 'Feasibility Report', types: '.docx, .pdf' },
    })
    component.onUpload()
    expect(inventoryService.uploadPropertyDocument).not.toHaveBeenCalled()

    component.category.set('Building energy model')
    expect(component.problem()).toBeNull()
    // a drawing is no kind of document that is offered
    component.category.set('Other')
    component.onSelectFile(fileList(file('plan.dxf')))
    expect(component.problem()).toEqual({ message: '{{category}} files must be {{types}}.', params: { category: 'Other', types: '.txt, .md, .docx, .pdf' } })
  })

  it('refuses a file of a type SEED does not keep', () => {
    component.onSelectFile(fileList(file('table.csv')))
    expect(component.problem()).toEqual({ message: "This type of file can't be uploaded." })
  })
})
