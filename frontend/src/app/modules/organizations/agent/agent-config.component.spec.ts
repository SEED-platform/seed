import type { ComponentFixture } from '@angular/core/testing'
import { fakeAsync, TestBed, tick } from '@angular/core/testing'
import { MatDialog } from '@angular/material/dialog'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { provideRouter } from '@angular/router'
import { BehaviorSubject, of, Subject, throwError } from 'rxjs'
import type { MockedObject, MockInstance } from 'vitest'
import type { AgentConfig, AgentDefaultKnowledge, AgentKnowledgeSource, AgentReading, AgentStatus } from '@seed/api'
import { AgentService, UserService } from '@seed/api'
import { ConfirmationService } from '@seed/services'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { AgentConfigComponent } from './agent-config.component'
import type { AgentUploadModalData } from './agent-upload-modal.component'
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

const makeConfig = ({
  sources = [],
  defaultItems = defaults,
  enabled = true,
  adminDisabled = false,
  reading = null,
}: {
  sources?: AgentKnowledgeSource[];
  defaultItems?: AgentDefaultKnowledge[];
  enabled?: boolean;
  adminDisabled?: boolean;
  reading?: AgentReading | null;
} = {}): AgentConfig => ({
  agent: {
    enabled,
    admin_disabled: adminDisabled,
    use_reference_library: true,
    property_questions: true,
    inventory_questions: true,
    efficiency_advice: true,
  },
  knowledge: {
    sources,
    totals: { sources: sources.length, contexts: 1234, tokens: 56_789, embedded_contexts: 600 },
  },
  defaults: defaultItems,
  documents: { documents: 4, contexts: 20, tokens: 3000, embedded_contexts: 10 },
  reading,
})

const reading: AgentReading = {
  counts: { indexed: 12, pending: 3, failed: 1, unsupported: 2 },
  in_progress: 0,
  failed: [
    {
      id: 41,
      source: 'document',
      filename: 'audit.pdf',
      property_view_id: 9,
      property_name: '100 Main St',
      error: 'The PDF is password protected.',
      created: '2026-01-15T00:00:00Z',
    },
    {
      // The same id as the document's, which a BuildingSync file can have
      id: 41,
      source: 'building_file',
      filename: 'audit.xml',
      property_view_id: 9,
      property_name: '100 Main St',
      error: 'The XML could not be read.',
      created: '2026-01-14T00:00:00Z',
    },
  ],
}

const healthy: AgentStatus = {
  enabled: true,
  server_enabled: true,
  llm: { reachable: true, chat_model: 'chat-model', embedding_model: 'embedding-model', semantic_search: true, location: 'local' },
  message: '',
}

describe('AgentConfigComponent', () => {
  let fixture: ComponentFixture<AgentConfigComponent>
  let component: AgentConfigComponent
  let agentService: MockedObject<AgentService>
  let confirmationService: MockedObject<ConfirmationService>
  let openDialog: MockInstance<MatDialog['open']>
  let snackBar: MockedObject<SnackBarService>
  let auth$: BehaviorSubject<{ requires_owner: boolean }>
  // The organization the user is in
  let org$: BehaviorSubject<number>
  // What the server says about the agent, which the page fetches fresh when it opens
  let serverStatus: AgentStatus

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
  const open = ({ owner = true, config = makeConfig(), status = healthy } = {}) => {
    auth$.next({ requires_owner: owner })
    serverStatus = status
    agentService.getConfig.mockReturnValue(of(config))
    fixture = TestBed.createComponent(AgentConfigComponent)
    component = fixture.componentInstance
    fixture.detectChanges()
    settle()
  }

  beforeEach(async () => {
    auth$ = new BehaviorSubject({ requires_owner: true })
    org$ = new BehaviorSubject(1)
    serverStatus = healthy
    const status$ = new BehaviorSubject<AgentStatus>(healthy)
    agentService = {
      getConfig: vi.fn().mockName('AgentService.getConfig'),
      getQuestionMap: vi.fn().mockName('AgentService.getQuestionMap').mockReturnValue(of({ data: [], scopes: [] })),
      getStatus: vi.fn().mockName('AgentService.getStatus'),
      updateConfig: vi.fn().mockName('AgentService.updateConfig'),
      addDefaultKnowledge: vi.fn().mockName('AgentService.addDefaultKnowledge'),
      reindexKnowledge: vi.fn().mockName('AgentService.reindexKnowledge'),
      deleteKnowledge: vi.fn().mockName('AgentService.deleteKnowledge'),
      readDocuments: vi.fn().mockName('AgentService.readDocuments'),
      readDocument: vi.fn().mockName('AgentService.readDocument'),
      readLibrary: vi.fn().mockName('AgentService.readLibrary'),
      status$: status$.asObservable(),
    } as unknown as MockedObject<AgentService>
    // As the service does: the status is the latest fetched
    agentService.getStatus.mockImplementation(() => {
      status$.next(serverStatus)
      return of(serverStatus)
    })
    confirmationService = { open: vi.fn().mockName('ConfirmationService.open') } as unknown as MockedObject<ConfirmationService>
    // The dialog's module provides the service, which a provider here wouldn't replace
    openDialog = vi.spyOn(MatDialog.prototype, 'open').mockReturnValue(undefined)
    snackBar = { success: vi.fn().mockName('SnackBarService.success') } as unknown as MockedObject<SnackBarService>
    const translations = Object.fromEntries(
      [
        DELETE_MESSAGE,
        'Reindex {{name}}',
        'Delete {{name}}',
        'Add {{name}}',
        '{{name}} is added',
        '{{embedded}} of {{contexts}} contexts',
        'Read {{name}} again',
      ].map((key) => [key, key]),
    )
    await TestBed.configureTestingModule({
      imports: [AgentConfigComponent, MatIconTestingModule, getTranslocoTestingModule(translations)],
      providers: [
        provideRouter([]),
        { provide: AgentService, useValue: agentService },
        { provide: ConfirmationService, useValue: confirmationService },
        { provide: SnackBarService, useValue: snackBar },
        { provide: UserService, useValue: { currentOrganizationId$: org$, auth$ } },
      ],
    }).compileComponents()
  })

  it("shows the organization's settings, usage, and reference library", fakeAsync(() => {
    open({ config: makeConfig({ sources: [source(1, { name: 'NYS TRM v13' }), source(2, { status: 'failed', error: 'No text found' })] }) })

    expect(agentService.getConfig).toHaveBeenCalledExactlyOnceWith(1)
    expect(text()).toContain('never shared with other organizations')
    expect(toggle('Agent enabled').getAttribute('aria-checked')).toBe('true')
    expect(text()).toContain('NYS TRM v13')
    expect(text()).toContain('No text found')
    // The usage: separated by thousands, and the share of contexts embedded
    expect(text()).toContain('56,789')
    expect(text()).toContain('1,234')
    expect(text()).toContain('50%')
  }))

  it('is the page of the documents of the agent, which has no action in its header', fakeAsync(() => {
    open()

    expect(component.pageConfig).toEqual({ title: 'Agent Documents', titleIcon: 'fa-solid:book-open' })
    expect(text()).toContain('Agent Documents')
    expect(text()).not.toMatch(/eTRM/i)
  }))

  it('fetches the status of the agent when it opens, which is not what it had before', fakeAsync(() => {
    open()

    expect(agentService.getStatus).toHaveBeenCalledExactlyOnceWith(1)
  }))

  it('explains how to add documents when there are none', fakeAsync(() => {
    open()

    expect(text()).toContain(
      'No documents have been added yet. Add the default TKBL and TRM documents, or upload your own, so that the agent can answer from them.',
    )
  }))

  it("shows the owner the map of questions for the organization's data, and no one else", fakeAsync(() => {
    open()
    expect(agentService.getQuestionMap).toHaveBeenCalledExactlyOnceWith(1)
    expect(text()).toContain('Questions the agent can answer')

    agentService.getQuestionMap.mockClear()
    open({ owner: false })
    expect(agentService.getQuestionMap).not.toHaveBeenCalled()
    expect(text()).not.toContain('Questions the agent can answer')
  }))

  describe('settings', () => {
    it('saves a change at once, and shows what the server saved', fakeAsync(() => {
      open()
      const saved = new Subject<AgentConfig>()
      agentService.updateConfig.mockReturnValue(saved)

      component.setEnabled(false)
      fixture.detectChanges()

      expect(agentService.updateConfig).toHaveBeenCalledExactlyOnceWith({ orgId: 1, enabled: false })
      expect(component.config().agent.enabled).toBe(false)
      expect(toggle('Agent enabled').getAttribute('aria-checked')).toBe('false')
      expect(toggle('Agent enabled').disabled).toBe(true)

      saved.next(makeConfig({ enabled: false }))
      saved.complete()
      fixture.detectChanges()
      expect(component.saving()).toBe(false)
      expect(toggle('Agent enabled').disabled).toBe(false)
    }))

    it('saves whether to use the reference library', fakeAsync(() => {
      open()
      agentService.updateConfig.mockReturnValue(of(makeConfig()))

      component.setUseReferenceLibrary(false)

      expect(agentService.updateConfig).toHaveBeenCalledExactlyOnceWith({ orgId: 1, useReferenceLibrary: false })
    }))

    it('switches one feature for the members, which needs the agent on', fakeAsync(() => {
      open()
      const config = makeConfig()
      agentService.updateConfig.mockReturnValue(of({ ...config, agent: { ...config.agent, inventory_questions: false } }))

      toggle('Questions about the inventory').click()
      fixture.detectChanges()

      expect(agentService.updateConfig).toHaveBeenCalledExactlyOnceWith({ orgId: 1, features: { inventory_questions: false } })
      expect(component.config().agent.inventory_questions).toBe(false)
      expect(component.config().agent.property_questions).toBe(true)

      open({ config: makeConfig({ enabled: false }) })
      expect(toggle('Efficiency measure advice').disabled).toBe(true)
    }))

    it('shows the model the server uses, which only its administrator can change', fakeAsync(() => {
      open({ status: { ...healthy, llm: { ...healthy.llm, location: 'remote', semantic_search: false } } })

      expect(text()).toContain('chat-model')
      expect(text()).toContain('embedding-model')
      expect(text()).toContain('Off (keyword search only)')
      expect(text()).toContain('Questions and excerpts from the documents are sent to a remote model.')
      expect(text()).toContain('Set by the SEED server administrator for every organization.')
    }))

    it('restores the setting when it cannot be saved', fakeAsync(() => {
      open()
      agentService.updateConfig.mockReturnValue(throwError(() => new Error('Forbidden')))

      component.setEnabled(false)
      fixture.detectChanges()

      expect(component.config().agent.enabled).toBe(true)
      expect(toggle('Agent enabled').getAttribute('aria-checked')).toBe('true')
    }))

    it('leaves the page of the organization the user moved to alone when a save for the one left succeeds', fakeAsync(() => {
      open()
      const saved = new Subject<AgentConfig>()
      agentService.updateConfig.mockReturnValue(saved)
      component.setEnabled(false)
      expect(component.saving()).toBe(true)

      agentService.getConfig.mockReturnValue(of(makeConfig({ sources: [source(9, { name: 'Other manual' })] })))
      org$.next(2)
      settle()
      expect(component.saving()).toBe(false)

      saved.next(makeConfig({ sources: [source(1, { name: 'First manual' })], enabled: false }))
      saved.complete()
      settle()

      expect(component.orgId).toBe(2)
      expect(component.sources().map(({ name }) => name)).toEqual(['Other manual'])
      expect(component.config().agent.enabled).toBe(true)
      expect(component.saving()).toBe(false)
    }))

    it('does not bring back the settings of the organization left when its save fails', fakeAsync(() => {
      open({ config: makeConfig({ sources: [source(1, { name: 'First manual' })] }) })
      const saved = new Subject<AgentConfig>()
      agentService.updateConfig.mockReturnValue(saved)
      component.setEnabled(false)

      agentService.getConfig.mockReturnValue(of(makeConfig({ sources: [source(9, { name: 'Other manual' })] })))
      org$.next(2)
      settle()
      saved.error(new Error('Forbidden'))
      settle()

      expect(component.sources().map(({ name }) => name)).toEqual(['Other manual'])
      expect(component.config().agent.enabled).toBe(true)
    }))

    it("can't be changed by someone who isn't an owner", fakeAsync(() => {
      open({ owner: false, config: makeConfig({ sources: [source(1)] }) })

      expect(toggle('Agent enabled').disabled).toBe(true)
      expect(toggle('Use the reference library in answers').disabled).toBe(true)
      expect(text()).toContain('Only organization owners can change these settings.')
      expect(toggle('Agent enabled').getAttribute('aria-describedby')).toContain('agent-owner-note')
      expect(labelled('Reindex Source 1').disabled).toBe(true)
      expect(labelled('Delete Source 1').disabled).toBe(true)
      expect(button('Add documents').disabled).toBe(true)
      expect(button('Add documents').getAttribute('aria-describedby')).toBe('agent-owner-note')

      component.setEnabled(false)
      component.openAddDocuments()
      expect(agentService.updateConfig).not.toHaveBeenCalled()
      expect(openDialog).not.toHaveBeenCalled()
    }))
  })

  describe('adding documents', () => {
    const position = (first: Element, second: Element) => first.compareDocumentPosition(second) & Node.DOCUMENT_POSITION_FOLLOWING

    it('has one button for it, under the table of documents', fakeAsync(() => {
      open({ config: makeConfig({ sources: [source(1)] }) })
      const buttons = [...element().querySelectorAll('button')].filter((item) => item.textContent.trim() === 'Add documents')

      expect(buttons.length).toBe(1)
      expect(buttons[0].disabled).toBe(false)
      expect(position(element().querySelector('table'), buttons[0])).toBeTruthy()
      expect(text()).toContain('Documents you add become the reference library of this organization.')
      expect(text()).toContain('no other organization can see or use them')
    }))

    it('has it under the message that there are no documents', fakeAsync(() => {
      open()
      const message = [...element().querySelectorAll('p')].find((item) => item.textContent.includes('No documents have been added yet'))

      expect(element().querySelector('table')).toBeNull()
      expect(position(message, button('Add documents'))).toBeTruthy()
    }))

    it('has no other buttons to add, and no section of default data, outside the dialog', fakeAsync(() => {
      open({ config: makeConfig({ sources: [source(1)] }) })

      for (const label of ['Add default TKBL data', 'Add default TRM data']) {
        expect(button(label)).toBeUndefined()
      }
      expect(text()).not.toContain('Default reference data')
      expect(labelled('Add ESTCP TKBL')).toBeNull()
    }))

    it('opens the dialog with the default documents, which loads the library again as they are added', fakeAsync(() => {
      open({ config: makeConfig({ sources: [source(1, { embedded_contexts: 100 })] }) })
      openDialog.mockReturnValue({ afterClosed: () => of(undefined) } as ReturnType<MatDialog['open']>)

      button('Add documents').click()
      tick(0)

      const [dialogComponent, { data }] = openDialog.mock.lastCall as unknown as [unknown, { data: AgentUploadModalData }]
      expect(dialogComponent).toBe(AgentUploadModalComponent)
      expect(data.orgId).toBe(1)
      expect(data.defaults).toEqual(defaults)
      expect(agentService.getConfig).toHaveBeenCalledTimes(1)

      data.changed()
      tick(0)

      expect(agentService.getConfig).toHaveBeenCalledTimes(2)
      component.ngOnDestroy()
    }))
  })

  describe('sources', () => {
    it('asks before deleting a source, and deletes it when confirmed', fakeAsync(() => {
      open({ config: makeConfig({ sources: [source(1, { name: '<b>Evil</b> TRM' })] }) })
      confirmationService.open.mockReturnValue({ afterClosed: () => of('confirmed') } as ReturnType<ConfirmationService['open']>)
      agentService.deleteKnowledge.mockReturnValue(of(null))

      labelled('Delete <b>Evil</b> TRM').click()
      tick(0)

      // The dialog shows its message as HTML, so the name is escaped
      const { message } = confirmationService.open.mock.lastCall[0]
      expect(message).toContain('&lt;b&gt;Evil&lt;/b&gt; TRM')
      expect(message).not.toContain('<b>')
      expect(agentService.deleteKnowledge).toHaveBeenCalledExactlyOnceWith({ orgId: 1, sourceId: 1 })
      expect(agentService.getConfig).toHaveBeenCalledTimes(2)
      component.ngOnDestroy()
    }))

    it("doesn't delete a source when the user cancels", fakeAsync(() => {
      open({ config: makeConfig({ sources: [source(1)] }) })
      confirmationService.open.mockReturnValue({ afterClosed: () => of(undefined) } as ReturnType<ConfirmationService['open']>)

      labelled('Delete Source 1').click()
      tick(0)

      expect(confirmationService.open).toHaveBeenCalled()
      expect(agentService.deleteKnowledge).not.toHaveBeenCalled()
      expect(agentService.getConfig).toHaveBeenCalledTimes(1)
    }))

    it('reindexes a source that is not being indexed', fakeAsync(() => {
      open({ config: makeConfig({ sources: [source(1), source(2, { status: 'pending' })] }) })
      agentService.reindexKnowledge.mockReturnValue(of(source(1, { status: 'pending' })))

      expect(labelled('Reindex Source 2').disabled).toBe(true)
      labelled('Reindex Source 1').click()
      component.ngOnDestroy()

      expect(agentService.reindexKnowledge).toHaveBeenCalledExactlyOnceWith({ orgId: 1, sourceId: 1 })
    }))
  })

  describe('indexing', () => {
    // Opens the page, which gets one of these (the last again) each time it checks
    const start = (...configs: AgentConfig[]) => {
      agentService.getConfig.mockImplementation(() => of(configs[Math.min(agentService.getConfig.mock.calls.length, configs.length) - 1]))
      auth$.next({ requires_owner: true })
      fixture = TestBed.createComponent(AgentConfigComponent)
      component = fixture.componentInstance
      fixture.detectChanges()
      settle()
    }
    const embedding = (embedded: number) => makeConfig({ sources: [source(1, { contexts: 2542, embedded_contexts: embedded })] })
    const checks = () => agentService.getConfig.mock.calls.length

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
      const pending = makeConfig({
        sources: [source(1, { embedded_contexts: 100 }), source(2, { status: 'pending', contexts: 0, embedded_contexts: 0 })],
      })

      // The page has stopped checking, until the action; then it checks as the library indexes
      const expectRestart = (act: () => void) => {
        start(makeConfig({ sources: [source(1, { embedded_contexts: 100 })] }))
        tick(60_000)
        expect(checks()).toBe(1)
        agentService.getConfig.mockImplementation(() => of(pending))

        act()
        tick(0)
        expect(checks()).toBe(2)
        tick(3000)
        expect(checks()).toBe(3)

        component.ngOnDestroy()
      }

      it('starts checking again when default documents are added', fakeAsync(() => {
        expectRestart(() => {
          openDialog.mockReturnValue({ afterClosed: () => of(undefined) } as ReturnType<MatDialog['open']>)
          button('Add documents').click()
          const { data } = openDialog.mock.lastCall[1] as { data: AgentUploadModalData }
          data.changed()
        })
      }))

      it('starts checking again when a file is uploaded', fakeAsync(() => {
        expectRestart(() => {
          openDialog.mockReturnValue({ afterClosed: () => of(source(2, { status: 'pending' })) } as ReturnType<MatDialog['open']>)
          component.openAddDocuments()
        })
      }))

      it('starts checking again when a source is reindexed', fakeAsync(() => {
        expectRestart(() => {
          agentService.reindexKnowledge.mockReturnValue(of(source(1, { status: 'pending' })))
          labelled('Reindex Source 1').click()
        })
      }))
    })

    it('stops checking when the page closes', fakeAsync(() => {
      agentService.getConfig.mockReturnValue(of(makeConfig({ sources: [source(1, { status: 'pending' })] })))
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
      agentService.getConfig.mockReturnValue(throwError(() => new Error('Server error')))
      fixture = TestBed.createComponent(AgentConfigComponent)
      component = fixture.componentInstance
      fixture.detectChanges()
      settle()

      expect(text()).toContain('The agent settings could not be loaded.')

      agentService.getConfig.mockReturnValue(of(makeConfig()))
      button('Retry').click()
      settle()

      expect(text()).not.toContain('could not be loaded')
      expect(toggle('Agent enabled')).toBeTruthy()
    }))
  })

  describe('uploading', () => {
    it('loads the library again when a file was uploaded, with a message that it is indexing', fakeAsync(() => {
      open({ config: makeConfig({ sources: [source(1)] }) })
      openDialog.mockReturnValue({ afterClosed: () => of(source(2, { status: 'pending' })) } as ReturnType<MatDialog['open']>)

      component.openAddDocuments()
      tick(0)

      expect(openDialog).toHaveBeenCalledExactlyOnceWith(AgentUploadModalComponent, expect.objectContaining({ width: '44rem' }))
      expect(snackBar.success).toHaveBeenCalled()
      expect(agentService.getConfig).toHaveBeenCalledTimes(2)
      component.ngOnDestroy()
    }))

    it('does nothing when the dialog closes without a file', fakeAsync(() => {
      open()
      openDialog.mockReturnValue({ afterClosed: () => of(undefined) } as ReturnType<MatDialog['open']>)

      component.openAddDocuments()
      tick(0)

      expect(snackBar.success).not.toHaveBeenCalled()
      expect(agentService.getConfig).toHaveBeenCalledTimes(1)
    }))
  })

  describe('when the agent is not set up', () => {
    const notice = (heading: string) => element().querySelector(`section[aria-label="${heading}"]`)
    const steps = (heading: string) =>
      [...notice(heading).querySelectorAll('ol > li')].map((item) => item.textContent.replace(/\s+/g, ' ').trim())
    const SERVER_OFF = 'The SEED Agent is not set up on this server'
    const NO_MODEL_SERVER = 'The SEED Agent cannot reach its model server'
    const serverOff: AgentStatus = { enabled: false, server_enabled: false, llm: null, message: '' }

    it('only says how to set it up, with the steps in order, when the server does not have it on', fakeAsync(() => {
      open({ status: serverOff })

      expect(notice(SERVER_OFF)).toBeTruthy()
      expect(notice(SERVER_OFF).textContent).toContain('Contact your SEED administrator and ask them to:')
      expect(notice(SERVER_OFF).querySelector('h2').textContent).toContain(SERVER_OFF)
      const list = steps(SERVER_OFF)
      expect(list.length).toBe(4)
      expect(list[0]).toContain('Install and start a model server that speaks the OpenAI API')
      expect(list[1]).toContain('Set SEED_AGENT_ENABLED=true in the environment of the SEED web server.')
      expect(list[1]).toContain('SEED_AGENT_LLM_URL')
      expect(list[2]).toContain('Restart the SEED web server and its Celery workers')
      expect(list[3]).toContain('Come back to this page')
      expect([...notice(SERVER_OFF).querySelectorAll('ol code')].map((code) => code.textContent)).toEqual([
        'SEED_AGENT_ENABLED=true',
        'http://127.0.0.1:1234/v1',
        'SEED_AGENT_LLM_URL',
        'SEED_AGENT_CHAT_MODEL',
        'SEED_AGENT_EMBED_MODEL',
      ])
      expect(notice(SERVER_OFF).textContent).toContain('The SEED Agent documentation describes these steps in detail.')
    }))

    it('shows nothing to change, and no failure to retry, when the server does not have it on', fakeAsync(() => {
      open({ status: serverOff })

      // Its settings and documents are not there to get
      expect(agentService.getConfig).not.toHaveBeenCalled()
      expect(element().querySelector('mat-slide-toggle')).toBeNull()
      expect(element().querySelector('table')).toBeNull()
      expect(element().querySelector('mat-progress-bar')).toBeNull()
      expect(button('Retry')).toBeUndefined()
      expect(button('Add documents')).toBeUndefined()
      expect(text()).not.toContain('could not be loaded')
      expect(text()).not.toContain('never shared with other organizations')
    }))

    it('says the model server cannot be reached, above the page, which still works', fakeAsync(() => {
      open({
        config: makeConfig({ sources: [source(1)] }),
        status: { ...healthy, llm: { ...healthy.llm, reachable: false }, message: 'The language model server could not be reached.' },
      })

      expect(notice(NO_MODEL_SERVER).textContent).toContain('The language model server could not be reached.')
      const list = steps(NO_MODEL_SERVER)
      expect(list.length).toBe(3)
      expect(list[0]).toContain('Check that the model server is running')
      expect(list[1]).toBe('Check that SEED_AGENT_LLM_URL points to it.')
      expect(list[2]).toContain('Restart the SEED web server if the setting was changed.')
      expect(notice(NO_MODEL_SERVER).querySelector('ol code').textContent).toBe('SEED_AGENT_LLM_URL')
      expect(notice(SERVER_OFF)).toBeNull()
      // Above the settings
      expect(
        notice(NO_MODEL_SERVER).compareDocumentPosition(element().querySelector('mat-slide-toggle')) & Node.DOCUMENT_POSITION_FOLLOWING,
      ).toBeTruthy()
      expect(toggle('Agent enabled')).toBeTruthy()
      expect(element().querySelector('table')).toBeTruthy()
      expect(button('Add documents').disabled).toBe(false)
    }))

    it('says the model server cannot be reached when there is none, as the status of a server without its settings', fakeAsync(() => {
      open({ status: { ...healthy, llm: null } })

      expect(notice(NO_MODEL_SERVER)).toBeTruthy()
      expect(toggle('Agent enabled')).toBeTruthy()
    }))

    it('says nothing else is wrong when the model server is reachable, or the organization turned the agent off', fakeAsync(() => {
      // The status of an organization that switched it off has no model server to report on, which is not an outage
      open({ status: { ...healthy, enabled: false, llm: null }, config: makeConfig({ enabled: false }) })

      expect(notice(NO_MODEL_SERVER)).toBeNull()
      expect(element().querySelector('section[aria-label^="The SEED Agent"]')).toBeNull()
      expect(toggle('Agent enabled').getAttribute('aria-checked')).toBe('false')
    }))

    it('says nothing when the status could not be fetched, which says nothing about the server', fakeAsync(() => {
      open({ status: { enabled: false } })

      expect(element().querySelector('section[aria-label^="The SEED Agent"]')).toBeNull()
      expect(agentService.getConfig).toHaveBeenCalled()
    }))
  })

  describe('reading property documents', () => {
    it('shows how reading went, with the documents that failed and the property of each', fakeAsync(() => {
      open({ config: makeConfig({ reading }) })

      expect(text()).toContain('Reading property documents')
      expect(text()).toContain('12')
      expect(text()).toContain('The PDF is password protected.')
      const link = element().querySelector<HTMLAnchorElement>('a[href="/properties/9"]')
      expect(link.textContent.trim()).toBe('100 Main St')
    }))

    it('reads one failed document again, and fetches the settings again', fakeAsync(() => {
      open({ config: makeConfig({ reading }) })
      agentService.readDocument.mockReturnValue(of({ queued: 1 }))
      agentService.getConfig.mockClear()

      labelled('Read audit.pdf again').click()
      settle()

      expect(agentService.readDocument).toHaveBeenCalledExactlyOnceWith({ orgId: 1, documentId: 41, source: 'document' })
      // The BuildingSync file with the same id is a separate request
      expect(labelled('Read audit.xml again').disabled).toBe(false)
      labelled('Read audit.xml again').click()
      settle()
      expect(agentService.readDocument).toHaveBeenCalledWith({ orgId: 1, documentId: 41, source: 'building_file' })
      expect(agentService.getConfig).toHaveBeenCalled()
    }))

    it('reads what is unread at once, and asks before reading everything again', fakeAsync(() => {
      open({ config: makeConfig({ reading, sources: [source(1)] }) })
      agentService.readDocuments.mockReturnValue(of({ queued: 3 }))
      agentService.readLibrary.mockReturnValue(of({ queued: 1 }))

      button('Read unread and failed documents').click()
      settle()
      expect(confirmationService.open).not.toHaveBeenCalled()
      expect(agentService.readDocuments).toHaveBeenCalledExactlyOnceWith({ orgId: 1, mode: 'pending' })

      confirmationService.open.mockReturnValue({ afterClosed: () => of(undefined) } as ReturnType<ConfirmationService['open']>)
      button('Read all documents again').click()
      settle()
      expect(agentService.readDocuments).toHaveBeenCalledTimes(1)

      confirmationService.open.mockReturnValue({ afterClosed: () => of('confirmed') } as ReturnType<ConfirmationService['open']>)
      button('Read all documents again').click()
      button('Read the whole library again').click()
      settle()
      expect(agentService.readDocuments).toHaveBeenCalledWith({ orgId: 1, mode: 'all' })
      expect(agentService.readLibrary).toHaveBeenCalledExactlyOnceWith({ orgId: 1, mode: 'all' })
    }))

    it('lets only owners start reading', fakeAsync(() => {
      open({ owner: false, config: makeConfig({ reading, sources: [source(1)] }) })

      expect(button('Read unread and failed documents').disabled).toBe(true)
      expect(button('Read all documents again').disabled).toBe(true)
      expect(button('Read the whole library again').disabled).toBe(true)
      expect(labelled('Read audit.pdf again').disabled).toBe(true)
    }))
  })

  it('says a SEED administrator switched the agent off, which the owner cannot undo', fakeAsync(() => {
    open({ config: makeConfig({ adminDisabled: true }) })

    expect(text()).toContain('A SEED administrator switched the agent off for this organization.')
    expect(toggle('Agent enabled').getAttribute('aria-checked')).toBe('false')
    expect(toggle('Agent enabled').disabled).toBe(true)
  }))
})
