import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { of, Subject, throwError } from 'rxjs'
import type { MockedObject } from 'vitest'
import type { AgentDocument } from '@seed/api'
import { MediaService } from '@seed/api'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { AgentDocumentsComponent } from './agent-documents.component'
import { viewableType } from './agent-documents.utils'

const document = (id: number, filename: string, overrides: Partial<AgentDocument> = {}): AgentDocument => ({
  id,
  source: 'document',
  filename,
  file_type: 'pdf',
  created: '2026-01-01T00:00:00Z',
  status: 'indexed',
  chunk_count: 3,
  indexed_at: null,
  error: null,
  file: `/api/v3/media/inventory_documents/${filename}`,
  ...overrides,
})

describe('viewableType', () => {
  it('shows a PDF as a PDF and the text files as plain text', () => {
    expect(viewableType('audit.pdf')).toBe('application/pdf')
    expect(viewableType('AUDIT.PDF')).toBe('application/pdf')
    for (const name of ['notes.txt', 'README.md', 'audit.xml', 'model.idf', 'model.osm', 'plan.dxf']) {
      expect(viewableType(name), name).toBe('text/plain;charset=utf-8')
    }
  })

  it('never shows a web page, an image, or an unknown file as itself', () => {
    for (const name of ['page.html', 'page.htm', 'logo.svg', 'report.docx', 'no-extension', 'x.constructor', 'x.', '.pdf.exe']) {
      expect(viewableType(name), name).toBeNull()
    }
  })
})

describe('AgentDocumentsComponent', () => {
  let fixture: ComponentFixture<AgentDocumentsComponent>
  let media: MockedObject<MediaService>
  let snackBar: MockedObject<SnackBarService>
  let createObjectURL: ReturnType<typeof vi.fn>
  let tab: { opener: unknown; location: { href: string }; close: ReturnType<typeof vi.fn> }

  const create = (documents: AgentDocument[]) => {
    fixture = TestBed.createComponent(AgentDocumentsComponent)
    fixture.componentRef.setInput('documents', documents)
    fixture.componentRef.setInput('loaded', true)
    fixture.detectChanges()
    return fixture.nativeElement as HTMLElement
  }
  const buttons = (root: HTMLElement) => Array.from(root.querySelectorAll<HTMLButtonElement>('li button')).map((button) => button.textContent?.trim())
  const click = (root: HTMLElement, label: string) => {
    root.querySelector<HTMLButtonElement>(`li button[aria-label="${label}"]`)?.click()
    fixture.detectChanges()
  }

  beforeEach(() => {
    media = { getBlob: vi.fn(), download: vi.fn() } as unknown as MockedObject<MediaService>
    snackBar = { alert: vi.fn() } as unknown as MockedObject<SnackBarService>
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule(), MatIconTestingModule],
      providers: [
        { provide: MediaService, useValue: media },
        { provide: SnackBarService, useValue: snackBar },
      ],
    })
    tab = { opener: 'the page', location: { href: 'about:blank' }, close: vi.fn() }
    vi.spyOn(window, 'open').mockReturnValue(tab as unknown as Window)
    createObjectURL = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:shown')
    vi.spyOn(URL, 'revokeObjectURL').mockReturnValue(undefined)
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.runAllTimers()
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it('offers Open only for what a browser can show, and Download for every file that exists', () => {
    const root = create([
      document(1, 'audit.pdf'),
      document(2, 'report.docx'),
      document(3, 'gone.pdf', { file: null }),
      document(4, 'measures.xml', { source: 'building_file' }),
    ])

    const rows = Array.from(root.querySelectorAll('li')).map((row) => Array.from(row.querySelectorAll('button')).map((button) => button.textContent?.trim()))
    expect(rows).toEqual([['Open', 'Download'], ['Download'], [], ['Open', 'Download']])
  })

  it('offers an upload even when there are no documents, and asks the page for it', () => {
    const root = create([])
    const uploads: unknown[] = []
    fixture.componentInstance.upload.subscribe(() => uploads.push(true))

    const upload = Array.from(root.querySelectorAll<HTMLButtonElement>('button')).find((button) => button.textContent?.trim() === 'Upload')
    expect(upload.disabled).toBe(false)
    upload.click()

    expect(uploads).toHaveLength(1)
  })

  it('names the file in what a screen reader hears', () => {
    const root = create([document(1, 'audit.pdf')])

    expect(Array.from(root.querySelectorAll('li button')).map((button) => button.getAttribute('aria-label'))).toEqual([
      'Open audit.pdf in a new tab',
      'Download audit.pdf',
    ])
  })

  it('downloads the file under its own name', () => {
    media.download.mockReturnValue(of(undefined))
    const root = create([document(1, 'audit.pdf')])

    click(root, 'Download audit.pdf')

    expect(media.download).toHaveBeenCalledWith('/api/v3/media/inventory_documents/audit.pdf', 'audit.pdf')
    expect(buttons(root)).toEqual(['Open', 'Download'])
  })

  it('opens a new tab at once, and shows the file in it as a PDF whatever it claims to be', () => {
    const fetched = new Subject<Blob>()
    media.getBlob.mockReturnValue(fetched)
    const root = create([document(1, 'audit.pdf')])

    click(root, 'Open audit.pdf in a new tab')

    expect(window.open).toHaveBeenCalledWith('about:blank', '_blank')
    expect(tab.opener).toBeNull()
    expect(tab.location.href).toBe('about:blank')
    expect(root.querySelector('li button')?.hasAttribute('disabled')).toBe(true)

    fetched.next(new Blob(['<html><script>alert(1)</script></html>'], { type: 'text/html' }))
    fetched.complete()
    fixture.detectChanges()

    expect(media.getBlob).toHaveBeenCalledWith('/api/v3/media/inventory_documents/audit.pdf')
    const [blob] = createObjectURL.mock.lastCall as [Blob]
    expect(blob.type).toBe('application/pdf')
    expect(tab.location.href).toBe('blob:shown')
    expect(tab.close).not.toHaveBeenCalled()
    expect(root.querySelector('li button')?.hasAttribute('disabled')).toBe(false)

    vi.advanceTimersByTime(120_000)
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:shown')
  })

  it('shows an XML file as text, not as a document that could run', () => {
    media.getBlob.mockReturnValue(of(new Blob(['<a/>'], { type: 'image/svg+xml' })))
    const root = create([document(1, 'audit.xml', { file: '/api/v3/media/buildingsync_files/audit.xml', source: 'building_file' })])

    click(root, 'Open audit.xml in a new tab')

    const [blob] = createObjectURL.mock.lastCall as [Blob]
    expect(blob.type).toBe('text/plain;charset=utf-8')
  })

  it('closes the new tab when the file cannot be fetched', () => {
    media.getBlob.mockReturnValue(throwError(() => new Error('nope')))
    const root = create([document(1, 'audit.pdf')])

    click(root, 'Open audit.pdf in a new tab')

    expect(tab.close).toHaveBeenCalled()
    expect(createObjectURL).not.toHaveBeenCalled()
    expect(root.querySelector('li button')?.hasAttribute('disabled')).toBe(false)
  })

  it('says to allow pop-ups when the browser blocks the new tab, and fetches nothing', () => {
    vi.mocked(window.open).mockReturnValue(null)
    const root = create([document(1, 'audit.pdf')])

    click(root, 'Open audit.pdf in a new tab')

    expect(snackBar.alert).toHaveBeenCalledWith('Allow pop-ups to open documents in a new tab, or download them instead.')
    expect(media.getBlob).not.toHaveBeenCalled()
  })
})
