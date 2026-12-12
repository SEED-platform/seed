import type { ComponentFixture } from '@angular/core/testing'
import { fakeAsync, TestBed, tick } from '@angular/core/testing'
import { MatDialog } from '@angular/material/dialog'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { provideRouter } from '@angular/router'
import { BehaviorSubject, of, Subject, throwError } from 'rxjs'
import type { AgentConfig, AgentDefaultKnowledge, AgentKnowledgeSource } from '@seed/api'
import { AgentService, UserService } from '@seed/api'
import { ConfirmationService } from '@seed/services'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { AgentConfigComponent } from './agent-config.component'
import { AgentUploadModalComponent } from './agent-upload-modal.component'

const DELETE_MESSAGE = 'Delete {{name}} from the reference library? The agent will no longer answer from it. This cannot be undone.'

const source = (id: number, overrides: Partial<AgentKnowledgeSource> = {}): AgentKnowledgeSource => ({
  id,
  name: `Source ${id}`,
  kind: 'TRM',
  origin: 'upload',
  default_key: null,
  filename: `source-${id}.pdf`,
  created: '2026-01-15T00:00:00Z',
  status: 'indexed',
  contexts: 100,
  tokens: 40_000,
  embedded_contexts: 50,
  indexed_at: '2026-01-15T00:05:00Z',
  error: null,
  ...overrides,
})

const defaults: AgentDefaultKnowledge[] = [
  { key: 'tkbl', name: 'ESTCP TKBL', kind: 'TKBL', description: 'Measures of the TKBL.', added: false },
  { key: 'nys-trm-v13', name: 'NYS TRM v13', kind: 'TRM', description: 'New York technical reference manual.', added: false },
]

const makeConfig = ({ sources = [] as AgentKnowledgeSource[], defaultItems = defaults, enabled = true } = {}): AgentConfig => ({
  agent: { enabled, use_reference_library: true },
  knowledge: {
    sources,
    totals: { sources: sources.length, contexts: 1234, tokens: 56_789, embedded_contexts: 600 },
  },
  defaults: defaultItems,
  documents: { documents: 4, contexts: 20, tokens: 3000, embedded_contexts: 10 },
})

describe('AgentConfigComponent', () => {
  let fixture: ComponentFixture<AgentConfigComponent>
  let component: AgentConfigComponent
  let agentService: jasmine.SpyObj<AgentService>
  let confirmationService: jasmine.SpyObj<ConfirmationService>
  let openDialog: jasmine.Spy<MatDialog['open']>
  let snackBar: jasmine.SpyObj<SnackBarService>
  let auth$: BehaviorSubject<{ requires_owner: boolean }>

  const element = () => fixture.nativeElement as HTMLElement
  const text = () => element().textContent.replace(/\s+/g, ' ')
  const button = (label: string) => [...element().querySelectorAll('button')].find((item) => item.textContent.trim() === label)
  const labelled = (label: string) => element().querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`)
  const toggle = (label: string) => {
    return [...element().querySelectorAll('mat-slide-toggle')].find((item) => item.textContent.includes(label)).querySelector('button')
  }
  const settle = () => {
    tick(0)
    fixture.detectChanges()
  }

  // Opens the page with the config the server returns, for an owner unless said
  const open = ({ owner = true, config = makeConfig() } = {}) => {
    auth$.next({ requires_owner: owner })
    agentService.getConfig.and.returnValue(of(config))
    fixture = TestBed.createComponent(AgentConfigComponent)
    component = fixture.componentInstance
    fixture.detectChanges()
    settle()
  }

  beforeEach(async () => {
    auth$ = new BehaviorSubject({ requires_owner: true })
    agentService = jasmine.createSpyObj<AgentService>('AgentService', [
      'getConfig',
      'updateConfig',
      'addDefaultKnowledge',
      'reindexKnowledge',
      'deleteKnowledge',
    ])
    confirmationService = jasmine.createSpyObj<ConfirmationService>('ConfirmationService', ['open'])
    // The dialog's module provides the service, which a provider here wouldn't replace
    openDialog = spyOn(MatDialog.prototype, 'open')
    snackBar = jasmine.createSpyObj<SnackBarService>('SnackBarService', ['success'])
    const translations = Object.fromEntries(
      [
        DELETE_MESSAGE,
        'Reindex {{name}}',
        'Delete {{name}}',
        'Add {{name}}',
        '{{name}} is added',
        '{{embedded}} of {{contexts}} contexts',
      ].map((key) => [key, key]),
    )
    await TestBed.configureTestingModule({
      imports: [AgentConfigComponent, MatIconTestingModule, getTranslocoTestingModule(translations)],
      providers: [
        provideRouter([]),
        { provide: AgentService, useValue: agentService },
        { provide: ConfirmationService, useValue: confirmationService },
        { provide: SnackBarService, useValue: snackBar },
        { provide: UserService, useValue: { currentOrganizationId$: of(1), auth$ } },
      ],
    }).compileComponents()
  })

  it("shows the organization's settings, usage, and reference library", fakeAsync(() => {
    open({ config: makeConfig({ sources: [source(1, { name: 'NYS TRM v13' }), source(2, { status: 'failed', error: 'No text found' })] }) })

    expect(agentService.getConfig).toHaveBeenCalledOnceWith(1)
    expect(text()).toContain('is never shared with other organizations')
    expect(toggle('Agent enabled').getAttribute('aria-checked')).toBe('true')
    expect(text()).toContain('NYS TRM v13')
    expect(text()).toContain('No text found')
    // The usage: separated by thousands, and the share of contexts embedded
    expect(text()).toContain('56,789')
    expect(text()).toContain('1,234')
    expect(text()).toContain('50%')
  }))

  it('explains how to add data when the library is empty', fakeAsync(() => {
    open()

    expect(text()).toContain('The reference library is empty.')
  }))

  describe('settings', () => {
    it('saves a change at once, and shows what the server saved', fakeAsync(() => {
      open()
      const saved = new Subject<AgentConfig>()
      agentService.updateConfig.and.returnValue(saved)

      component.setEnabled(false)
      fixture.detectChanges()

      expect(agentService.updateConfig).toHaveBeenCalledOnceWith({ orgId: 1, enabled: false })
      expect(component.config().agent.enabled).toBeFalse()
      expect(toggle('Agent enabled').getAttribute('aria-checked')).toBe('false')
      expect(toggle('Agent enabled').disabled).toBeTrue()

      saved.next(makeConfig({ enabled: false }))
      saved.complete()
      fixture.detectChanges()
      expect(component.saving()).toBeFalse()
      expect(toggle('Agent enabled').disabled).toBeFalse()
    }))

    it('saves whether to use the reference library', fakeAsync(() => {
      open()
      agentService.updateConfig.and.returnValue(of(makeConfig()))

      component.setUseReferenceLibrary(false)

      expect(agentService.updateConfig).toHaveBeenCalledOnceWith({ orgId: 1, useReferenceLibrary: false })
    }))

    it('restores the setting when it cannot be saved', fakeAsync(() => {
      open()
      agentService.updateConfig.and.returnValue(throwError(() => new Error('Forbidden')))

      component.setEnabled(false)
      fixture.detectChanges()

      expect(component.config().agent.enabled).toBeTrue()
      expect(toggle('Agent enabled').getAttribute('aria-checked')).toBe('true')
    }))

    it("can't be changed by someone who isn't an owner", fakeAsync(() => {
      open({ owner: false, config: makeConfig({ sources: [source(1)] }) })

      expect(toggle('Agent enabled').disabled).toBeTrue()
      expect(toggle('Use the reference library in answers').disabled).toBeTrue()
      expect(text()).toContain('Only organization owners can change these settings.')
      expect(toggle('Agent enabled').getAttribute('aria-describedby')).toContain('agent-owner-note')
      expect(labelled('Reindex Source 1').disabled).toBeTrue()
      expect(labelled('Delete Source 1').disabled).toBeTrue()
      expect(button('Add default TKBL data').disabled).toBeTrue()
      expect(component.pageConfig().action).toBeUndefined()

      component.setEnabled(false)
      component.addDefaults(['tkbl'])
      expect(agentService.updateConfig).not.toHaveBeenCalled()
      expect(agentService.addDefaultKnowledge).not.toHaveBeenCalled()
    }))
  })

  describe('default data', () => {
    it('adds the default data of a kind, and then loads the library again', fakeAsync(() => {
      open()
      agentService.addDefaultKnowledge.and.returnValue(of({ queued: [source(3, { status: 'pending' })], skipped: [] }))

      button('Add default TKBL data').click()
      tick(0)

      expect(agentService.addDefaultKnowledge).toHaveBeenCalledOnceWith({ orgId: 1, keys: ['tkbl'] })
      expect(agentService.getConfig).toHaveBeenCalledTimes(2)
      component.ngOnDestroy()
    }))

    it('adds one default, and shows the ones added', fakeAsync(() => {
      open({ config: makeConfig({ defaultItems: [{ ...defaults[0], added: true }, defaults[1]] }) })
      agentService.addDefaultKnowledge.and.returnValue(of({ queued: [], skipped: [] }))

      expect(labelled('ESTCP TKBL is added').disabled).toBeTrue()
      expect(button('Default TKBL data added').disabled).toBeTrue()
      labelled('Add NYS TRM v13').click()

      expect(agentService.addDefaultKnowledge).toHaveBeenCalledOnceWith({ orgId: 1, keys: ['nys-trm-v13'] })
      component.ngOnDestroy()
    }))
  })

  describe('sources', () => {
    it('asks before deleting a source, and deletes it when confirmed', fakeAsync(() => {
      open({ config: makeConfig({ sources: [source(1, { name: '<b>Evil</b> TRM' })] }) })
      confirmationService.open.and.returnValue({ afterClosed: () => of('confirmed') } as ReturnType<ConfirmationService['open']>)
      agentService.deleteKnowledge.and.returnValue(of(null))

      labelled('Delete <b>Evil</b> TRM').click()
      tick(0)

      // The dialog shows its message as HTML, so the name is escaped
      const { message } = confirmationService.open.calls.mostRecent().args[0]
      expect(message).toContain('&lt;b&gt;Evil&lt;/b&gt; TRM')
      expect(message).not.toContain('<b>')
      expect(agentService.deleteKnowledge).toHaveBeenCalledOnceWith({ orgId: 1, sourceId: 1 })
      expect(agentService.getConfig).toHaveBeenCalledTimes(2)
      component.ngOnDestroy()
    }))

    it("doesn't delete a source when the user cancels", fakeAsync(() => {
      open({ config: makeConfig({ sources: [source(1)] }) })
      confirmationService.open.and.returnValue({ afterClosed: () => of(undefined) } as ReturnType<ConfirmationService['open']>)

      labelled('Delete Source 1').click()
      tick(0)

      expect(confirmationService.open).toHaveBeenCalled()
      expect(agentService.deleteKnowledge).not.toHaveBeenCalled()
      expect(agentService.getConfig).toHaveBeenCalledTimes(1)
    }))

    it('reindexes a source that is not being indexed', fakeAsync(() => {
      open({ config: makeConfig({ sources: [source(1), source(2, { status: 'pending' })] }) })
      agentService.reindexKnowledge.and.returnValue(of(source(1, { status: 'pending' })))

      expect(labelled('Reindex Source 2').disabled).toBeTrue()
      labelled('Reindex Source 1').click()
      component.ngOnDestroy()

      expect(agentService.reindexKnowledge).toHaveBeenCalledOnceWith({ orgId: 1, sourceId: 1 })
    }))
  })

  describe('indexing', () => {
    // Opens the page, which gets one of these (the last again) each time it checks
    const start = (...configs: AgentConfig[]) => {
      agentService.getConfig.and.callFake(() => of(configs[Math.min(agentService.getConfig.calls.count(), configs.length) - 1]))
      auth$.next({ requires_owner: true })
      fixture = TestBed.createComponent(AgentConfigComponent)
      component = fixture.componentInstance
      fixture.detectChanges()
      settle()
    }
    const embedding = (embedded: number) => makeConfig({ sources: [source(1, { contexts: 2542, embedded_contexts: embedded })] })
    const checks = () => agentService.getConfig.calls.count()

    it('checks again every few seconds while a source is pending, and once more when it finishes', fakeAsync(() => {
      const pending = makeConfig({ sources: [source(1, { status: 'pending', contexts: 0, tokens: 0, embedded_contexts: 0 })] })
      const indexed = makeConfig({ sources: [source(1, { embedded_contexts: 100 })] })
      start(pending, pending, indexed, indexed)

      expect(checks()).toBe(1)
      tick(2999)
      expect(checks()).toBe(1)
      tick(1)
      expect(checks()).toBe(2)
      tick(3000)
      expect(checks()).toBe(3)
      expect(component.sources()[0].status).toBe('indexed')

      // It finished since the last check, whose embedding it had to see
      tick(3000)
      expect(checks()).toBe(4)

      // Nothing is pending or changing, so it stops
      tick(60_000)
      expect(checks()).toBe(4)
    }))

    it('keeps checking while the contexts of an indexed source are being embedded', fakeAsync(() => {
      start(embedding(480), embedding(992), embedding(1472), embedding(2542), embedding(2542))

      expect(component.sources()[0].embedded_contexts).toBe(480)
      for (const embedded of [992, 1472, 2542]) {
        tick(3000)
        expect(component.sources()[0].embedded_contexts).toBe(embedded)
      }
      expect(checks()).toBe(4)
      // Embedded more than at the check before, so it checks again
      tick(3000)
      expect(checks()).toBe(5)

      // Then no more were embedded, and none is pending
      tick(60_000)
      expect(checks()).toBe(5)
    }))

    it('stops after an unchanged check when no contexts are embedded, e.g., without an embedding model', fakeAsync(() => {
      start(embedding(0))

      expect(checks()).toBe(1)
      tick(3000)
      expect(checks()).toBe(2)

      tick(60_000)
      expect(checks()).toBe(2)
    }))

    it("doesn't check again when everything is embedded", fakeAsync(() => {
      start(embedding(2542))

      tick(60_000)

      expect(checks()).toBe(1)
    }))

    describe('after a change to the library', () => {
      const pending = makeConfig({ sources: [source(1, { embedded_contexts: 100 }), source(2, { status: 'pending', contexts: 0, embedded_contexts: 0 })] })

      // The page has stopped checking, until the action; then it checks as the library indexes
      const expectRestart = (act: () => void) => {
        start(makeConfig({ sources: [source(1, { embedded_contexts: 100 })] }))
        tick(60_000)
        expect(checks()).toBe(1)
        agentService.getConfig.and.callFake(() => of(pending))

        act()
        tick(0)
        expect(checks()).toBe(2)
        tick(3000)
        expect(checks()).toBe(3)

        component.ngOnDestroy()
      }

      it('starts checking again when default data is added', fakeAsync(() => {
        expectRestart(() => {
          agentService.addDefaultKnowledge.and.returnValue(of({ queued: [source(2, { status: 'pending' })], skipped: [] }))
          button('Add default TKBL data').click()
        })
      }))

      it('starts checking again when a file is uploaded', fakeAsync(() => {
        expectRestart(() => {
          openDialog.and.returnValue({ afterClosed: () => of(source(2, { status: 'pending' })) } as ReturnType<MatDialog['open']>)
          component.openUpload()
        })
      }))

      it('starts checking again when a source is reindexed', fakeAsync(() => {
        expectRestart(() => {
          agentService.reindexKnowledge.and.returnValue(of(source(1, { status: 'pending' })))
          labelled('Reindex Source 1').click()
        })
      }))
    })

    it('stops checking when the page closes', fakeAsync(() => {
      agentService.getConfig.and.returnValue(of(makeConfig({ sources: [source(1, { status: 'pending' })] })))
      fixture = TestBed.createComponent(AgentConfigComponent)
      component = fixture.componentInstance
      fixture.detectChanges()
      tick(0)
      tick(3000)
      expect(agentService.getConfig).toHaveBeenCalledTimes(2)

      fixture.destroy()
      tick(30_000)

      expect(agentService.getConfig).toHaveBeenCalledTimes(2)
    }))

    it('offers to try again when the library cannot be loaded', fakeAsync(() => {
      agentService.getConfig.and.returnValue(throwError(() => new Error('Server error')))
      fixture = TestBed.createComponent(AgentConfigComponent)
      component = fixture.componentInstance
      fixture.detectChanges()
      settle()

      expect(text()).toContain('The agent settings could not be loaded.')

      agentService.getConfig.and.returnValue(of(makeConfig()))
      button('Retry').click()
      settle()

      expect(text()).not.toContain('could not be loaded')
      expect(toggle('Agent enabled')).toBeTruthy()
    }))
  })

  describe('uploading', () => {
    it('opens the upload dialog for the organization, and loads the library again when a file was added', fakeAsync(() => {
      open({ config: makeConfig({ sources: [source(1)] }) })
      openDialog.and.returnValue({ afterClosed: () => of(source(2, { status: 'pending' })) } as ReturnType<MatDialog['open']>)

      component.openUpload()
      tick(0)

      expect(openDialog).toHaveBeenCalledOnceWith(AgentUploadModalComponent, { width: '40rem', data: { orgId: 1 } })
      expect(snackBar.success).toHaveBeenCalled()
      expect(agentService.getConfig).toHaveBeenCalledTimes(2)
      component.ngOnDestroy()
    }))

    it('does nothing when the dialog closes without a file', fakeAsync(() => {
      open()
      openDialog.and.returnValue({ afterClosed: () => of(undefined) } as ReturnType<MatDialog['open']>)

      component.openUpload()
      tick(0)

      expect(snackBar.success).not.toHaveBeenCalled()
      expect(agentService.getConfig).toHaveBeenCalledTimes(1)
    }))

    it('is the action of the page, for owners', fakeAsync(() => {
      open()

      expect(component.pageConfig().action).toBe(component.openUpload)
      expect(component.pageConfig().actionText).toBe('Upload TRM / eTRM data')
    }))
  })
})
