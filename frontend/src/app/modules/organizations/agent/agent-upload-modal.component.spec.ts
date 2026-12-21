import type { HttpEvent } from '@angular/common/http'
import { HttpErrorResponse, HttpEventType, HttpResponse } from '@angular/common/http'
import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { NEVER, Subject, throwError } from 'rxjs'
import type { Mock, MockedObject } from 'vitest'
import type { AgentDefaultKnowledge, AgentKnowledgeSource } from '@seed/api'
import { AgentService } from '@seed/api'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import type { AgentUploadModalData } from './agent-upload-modal.component'
import { AgentUploadModalComponent, isAgentUploadFile } from './agent-upload-modal.component'

const created = { id: 9, name: 'Uploaded TRM', status: 'pending' } as AgentKnowledgeSource

const fileList = (...files: File[]) => files as unknown as FileList

const defaults: AgentDefaultKnowledge[] = [
  { key: 'tkbl', name: 'ESTCP TKBL', kind: 'TKBL', description: 'Measures of the TKBL.', added: false },
  { key: 'nys-trm-v13', name: 'NYS TRM v13', kind: 'TRM', description: 'New York technical reference manual.', added: true },
]

describe('isAgentUploadFile', () => {
  it('accepts the files the agent reads, whatever the case', () => {
    for (const name of ['trm.pdf', 'notes.TXT', 'guide.md', 'measures.json', 'measures.CSV']) {
      expect(isAgentUploadFile(name), name).toBe(true)
    }
  })

  it('rejects other files', () => {
    for (const name of ['setup.exe', 'sheet.xlsx', 'pdf', 'trm.pdf.zip']) {
      expect(isAgentUploadFile(name), name).toBe(false)
    }
  })
})

describe('AgentUploadModalComponent', () => {
  let component: AgentUploadModalComponent
  let agentService: MockedObject<AgentService>
  let dialogRef: MockedObject<MatDialogRef<AgentUploadModalComponent>>
  let upload$: Subject<HttpEvent<AgentKnowledgeSource>>

  const pdf = new File(['content'], 'trm.pdf', { type: 'application/pdf' })

  beforeEach(() => {
    upload$ = new Subject<HttpEvent<AgentKnowledgeSource>>()
    agentService = { uploadKnowledge: vi.fn().mockName('AgentService.uploadKnowledge') } as unknown as MockedObject<AgentService>
    agentService.uploadKnowledge.mockReturnValue(upload$)
    dialogRef = { close: vi.fn().mockName('MatDialogRef.close') } as unknown as MockedObject<MatDialogRef<AgentUploadModalComponent>>
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        { provide: AgentService, useValue: agentService },
        { provide: MAT_DIALOG_DATA, useValue: { orgId: 1, defaults: [], changed: () => undefined } satisfies AgentUploadModalData },
        { provide: MatDialogRef, useValue: dialogRef },
      ],
    })
    component = TestBed.runInInjectionContext(() => new AgentUploadModalComponent())
  })

  it("can't upload before a file is chosen", () => {
    component.upload()

    expect(agentService.uploadKnowledge).not.toHaveBeenCalled()
  })

  it('rejects a file the agent cannot read, with why', () => {
    component.selectFile(fileList(new File(['x'], 'setup.exe')))

    expect(component.file()).toBeNull()
    expect(component.fileError()).toBe('Choose a PDF, DOCX, TXT, MD, JSON, or CSV file')

    component.selectFile(fileList(pdf))
    expect(component.file()).toBe(pdf)
    expect(component.fileError()).toBeNull()
  })

  it('uploads the file with its kind and name, showing its progress, and closes with the new source', () => {
    component.selectFile(fileList(pdf))
    component.form.setValue({ kind: 'trm', name: '  My TRM  ' })

    component.upload()
    expect(agentService.uploadKnowledge).toHaveBeenCalledExactlyOnceWith({ orgId: 1, file: pdf, kind: 'trm', name: 'My TRM' })
    expect(component.uploading()).toBe(true)
    expect(component.form.disabled).toBe(true)

    upload$.next({ type: HttpEventType.UploadProgress, loaded: 25, total: 100 })
    expect(component.progress()).toBe(25)
    expect(component.processing()).toBe(false)

    upload$.next({ type: HttpEventType.UploadProgress, loaded: 100, total: 100 })
    expect(component.processing()).toBe(true)

    upload$.next(new HttpResponse({ status: 201, body: created }))
    expect(dialogRef.close).toHaveBeenCalledExactlyOnceWith(created)
  })

  it("doesn't upload again while uploading", () => {
    component.selectFile(fileList(pdf))

    component.upload()
    component.upload()

    expect(agentService.uploadKnowledge).toHaveBeenCalledTimes(1)
  })

  it('shows the message of a file the server refuses, and allows another try', () => {
    component.selectFile(fileList(pdf))
    component.upload()

    upload$.error(new HttpErrorResponse({ status: 400, error: { status: 'error', message: 'The file has no text' } }))

    expect(component.error()).toBe('The file has no text')
    expect(component.uploading()).toBe(false)
    expect(component.form.enabled).toBe(true)
    expect(dialogRef.close).not.toHaveBeenCalled()
  })

  it('shows a general error when the server gives no message', () => {
    component.selectFile(fileList(pdf))
    component.upload()

    upload$.error(new HttpErrorResponse({ status: 500, error: '<html>Server error</html>' }))

    expect(component.error()).toBe('The file could not be uploaded')
  })

  it('cancels an upload by closing', () => {
    component.selectFile(fileList(pdf))
    component.upload()
    expect(upload$.observed).toBe(true)

    component.close()

    expect(upload$.observed).toBe(false)
    expect(dialogRef.close).toHaveBeenCalledExactlyOnceWith()
  })
})

describe('AgentUploadModalComponent adding documents', () => {
  let fixture: ComponentFixture<AgentUploadModalComponent>
  let component: AgentUploadModalComponent
  let agentService: MockedObject<AgentService>
  let dialogRef: MockedObject<MatDialogRef<AgentUploadModalComponent>>
  let changed: Mock

  const element = () => fixture.nativeElement as HTMLElement
  const text = () => element().textContent.replace(/\s+/g, ' ')
  const labelled = (label: string) => element().querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`)

  // Async, for the translations to load before the dialog renders
  const open = async (items: AgentDefaultKnowledge[] = defaults) => {
    await TestBed.configureTestingModule({
      imports: [
        AgentUploadModalComponent,
        MatIconTestingModule,
        getTranslocoTestingModule({
          'Accepted files: {{types}}': 'Accepted files: {{types}}',
          'Add {{name}}': 'Add {{name}}',
          '{{name}} is added': '{{name}} is added',
        }),
      ],
      providers: [
        { provide: AgentService, useValue: agentService },
        { provide: MAT_DIALOG_DATA, useValue: { orgId: 1, defaults: items, changed } satisfies AgentUploadModalData },
        { provide: MatDialogRef, useValue: dialogRef },
      ],
    }).compileComponents()
    fixture = TestBed.createComponent(AgentUploadModalComponent)
    component = fixture.componentInstance
    fixture.detectChanges()
    await fixture.whenStable()
    fixture.detectChanges()
  }

  beforeEach(() => {
    agentService = {
      addDefaultKnowledge: vi.fn().mockName('AgentService.addDefaultKnowledge'),
      uploadKnowledge: vi.fn().mockName('AgentService.uploadKnowledge'),
    } as unknown as MockedObject<AgentService>
    // The dialog's header waits for it to open
    dialogRef = {
      close: vi.fn().mockName('MatDialogRef.close'),
      afterOpened: vi.fn().mockName('MatDialogRef.afterOpened').mockReturnValue(NEVER),
    } as unknown as MockedObject<MatDialogRef<AgentUploadModalComponent>>
    changed = vi.fn().mockName('changed')
  })

  it('says what adding does, and then offers the default documents or an upload of your own', async () => {
    await open()

    expect(element().querySelector('h2').textContent).toContain('Add documents')
    expect(text()).toContain('Documents you add become the reference library of this organization')
    expect(text()).toContain('copied into this organization only')
    expect([...element().querySelectorAll('h3')].map((heading) => heading.textContent.trim())).toEqual([
      'Default documents',
      'Upload your own',
    ])
  })

  it('lists each default document with its kind and description, and whether it is added', async () => {
    await open()

    expect(text()).toContain('ESTCP TKBL')
    expect(text()).toContain('TKBL')
    expect(text()).toContain('Measures of the TKBL.')
    expect(text()).toContain('New York technical reference manual.')
    expect(labelled('Add ESTCP TKBL').textContent.trim()).toBe('Add')
    expect(labelled('Add ESTCP TKBL').disabled).toBe(false)
    expect(labelled('NYS TRM v13 is added').textContent.trim()).toBe('Added')
    expect(labelled('NYS TRM v13 is added').disabled).toBe(true)
  })

  it('adds a default document, which then shows as added, and tells the page, leaving the dialog open for more', async () => {
    const added = new Subject<{ queued: AgentKnowledgeSource[]; skipped: string[] }>()
    agentService.addDefaultKnowledge.mockReturnValue(added)
    await open()

    labelled('Add ESTCP TKBL').click()
    fixture.detectChanges()
    expect(agentService.addDefaultKnowledge).toHaveBeenCalledExactlyOnceWith({ orgId: 1, keys: ['tkbl'] })
    // Not twice while it is added
    expect(labelled('Add ESTCP TKBL').disabled).toBe(true)
    expect(changed).not.toHaveBeenCalled()

    added.next({ queued: [], skipped: [] })
    added.complete()
    fixture.detectChanges()

    expect(labelled('ESTCP TKBL is added').textContent.trim()).toBe('Added')
    expect(changed).toHaveBeenCalledTimes(1)
    expect(dialogRef.close).not.toHaveBeenCalled()
  })

  it('leaves a default document that could not be added, which the service reports, to try again', async () => {
    agentService.addDefaultKnowledge.mockReturnValue(throwError(() => new Error('Error adding reference data')))
    await open()

    labelled('Add ESTCP TKBL').click()
    fixture.detectChanges()

    expect(changed).not.toHaveBeenCalled()
    expect(labelled('Add ESTCP TKBL').disabled).toBe(false)
  })

  it('offers no default documents when the organization has none, only the upload', async () => {
    await open([])

    expect([...element().querySelectorAll('h3')].map((heading) => heading.textContent.trim())).toEqual(['Upload your own'])
  })

  it('has the upload form: a file of the formats the agent reads, its kind (TRM or other) and name, and that it is private', async () => {
    await open()

    expect(text()).toContain('Accepted files: PDF, DOCX, TXT, MD, JSON, CSV')
    expect(text()).toContain('The file is private to this organization.')
    expect(element().querySelector<HTMLInputElement>('input[type=file]').accept).toBe('.pdf,.docx,.txt,.md,.json,.csv')
    expect(component.kinds.map(({ value, label }) => [value, label])).toEqual([
      ['trm', 'TRM'],
      ['other', 'Other'],
    ])
    expect([...element().querySelectorAll('button')].find((item) => item.textContent.trim() === 'Upload').disabled).toBe(true)
  })
})
