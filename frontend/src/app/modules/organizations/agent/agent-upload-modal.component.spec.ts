import type { HttpEvent } from '@angular/common/http'
import { HttpErrorResponse, HttpEventType, HttpResponse } from '@angular/common/http'
import { TestBed } from '@angular/core/testing'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { Subject } from 'rxjs'
import type { AgentKnowledgeSource } from '@seed/api'
import { AgentService } from '@seed/api'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { AgentUploadModalComponent, isAgentUploadFile } from './agent-upload-modal.component'

const created = { id: 9, name: 'Uploaded TRM', status: 'pending' } as AgentKnowledgeSource

const fileList = (...files: File[]) => files as unknown as FileList

describe('isAgentUploadFile', () => {
  it('accepts the files the agent reads, whatever the case', () => {
    for (const name of ['trm.pdf', 'notes.TXT', 'guide.md', 'etrm.json', 'measures.CSV']) {
      expect(isAgentUploadFile(name)).withContext(name).toBeTrue()
    }
  })

  it('rejects other files', () => {
    for (const name of ['setup.exe', 'sheet.xlsx', 'pdf', 'trm.pdf.zip']) {
      expect(isAgentUploadFile(name)).withContext(name).toBeFalse()
    }
  })
})

describe('AgentUploadModalComponent', () => {
  let component: AgentUploadModalComponent
  let agentService: jasmine.SpyObj<AgentService>
  let dialogRef: jasmine.SpyObj<MatDialogRef<AgentUploadModalComponent>>
  let upload$: Subject<HttpEvent<AgentKnowledgeSource>>

  const pdf = new File(['content'], 'trm.pdf', { type: 'application/pdf' })

  beforeEach(() => {
    upload$ = new Subject<HttpEvent<AgentKnowledgeSource>>()
    agentService = jasmine.createSpyObj<AgentService>('AgentService', ['uploadKnowledge'])
    agentService.uploadKnowledge.and.returnValue(upload$)
    dialogRef = jasmine.createSpyObj<MatDialogRef<AgentUploadModalComponent>>('MatDialogRef', ['close'])
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        { provide: AgentService, useValue: agentService },
        { provide: MAT_DIALOG_DATA, useValue: { orgId: 1 } },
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
    expect(component.fileError()).toBe('Choose a PDF, TXT, MD, JSON, or CSV file')

    component.selectFile(fileList(pdf))
    expect(component.file()).toBe(pdf)
    expect(component.fileError()).toBeNull()
  })

  it('uploads the file with its kind and name, showing its progress, and closes with the new source', () => {
    component.selectFile(fileList(pdf))
    component.form.setValue({ kind: 'etrm', name: '  My eTRM  ' })

    component.upload()
    expect(agentService.uploadKnowledge).toHaveBeenCalledOnceWith({ orgId: 1, file: pdf, kind: 'etrm', name: 'My eTRM' })
    expect(component.uploading()).toBeTrue()
    expect(component.form.disabled).toBeTrue()

    upload$.next({ type: HttpEventType.UploadProgress, loaded: 25, total: 100 })
    expect(component.progress()).toBe(25)
    expect(component.processing()).toBeFalse()

    upload$.next({ type: HttpEventType.UploadProgress, loaded: 100, total: 100 })
    expect(component.processing()).toBeTrue()

    upload$.next(new HttpResponse({ status: 201, body: created }))
    expect(dialogRef.close).toHaveBeenCalledOnceWith(created)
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
    expect(component.uploading()).toBeFalse()
    expect(component.form.enabled).toBeTrue()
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
    expect(upload$.observed).toBeTrue()

    component.close()

    expect(upload$.observed).toBeFalse()
    expect(dialogRef.close).toHaveBeenCalledOnceWith()
  })
})
