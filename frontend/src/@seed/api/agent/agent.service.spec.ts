import type { HttpDownloadProgressEvent } from '@angular/common/http'
import { HttpEventType, provideHttpClient } from '@angular/common/http'
import type { TestRequest } from '@angular/common/http/testing'
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing'
import { TestBed } from '@angular/core/testing'
import { BehaviorSubject, firstValueFrom, lastValueFrom, of, throwError } from 'rxjs'
import type { MockedObject } from 'vitest'
import { ErrorService } from '@seed/services'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { UserService } from '../user'
import { AgentService } from './agent.service'
import type { AgentConfig, AgentEvent, AgentKnowledgeSource, AgentStatus } from './agent.types'

const STATUS_URL = '/api/v4/agent/status/?organization_id=1'
const ASK_URL = '/api/v4/agent/property_views/7/ask/?organization_id=1'
const INVENTORY_ASK_URL = '/api/v4/agent/inventory/ask/?organization_id=1'
const INVENTORY_EXAMPLES_URL = '/api/v4/agent/inventory/examples/?organization_id=1&cycle_id=5'
const ADVISE_URL = '/api/v4/agent/property_views/7/advise/?organization_id=1'

const line = (event: AgentEvent) => `${JSON.stringify(event)}\n`

describe('AgentService', () => {
  let service: AgentService
  let http: HttpTestingController
  let snackBar: MockedObject<SnackBarService>
  let errorService: MockedObject<ErrorService>

  beforeEach(() => {
    snackBar = { success: vi.fn().mockName('SnackBarService.success') } as unknown as MockedObject<SnackBarService>
    errorService = { handleError: vi.fn().mockName('ErrorService.handleError') } as unknown as MockedObject<ErrorService>
    errorService.handleError.mockImplementation((_error, message) => throwError(() => new Error(message)))
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: UserService, useValue: { currentOrganizationId$: of(1) } },
        { provide: ErrorService, useValue: errorService },
        { provide: SnackBarService, useValue: snackBar },
      ],
    })
    service = TestBed.inject(AgentService)
    http = TestBed.inject(HttpTestingController)
  })

  afterEach(() => {
    http.verify()
  })

  const progress = (req: TestRequest, partialText: string) => {
    req.event({ type: HttpEventType.DownloadProgress, loaded: partialText.length, partialText } as HttpDownloadProgressEvent)
  }

  // Collects what a question's answer emits, until it completes
  const collect = (events$: ReturnType<AgentService['askProperty']>) => {
    const events: AgentEvent[] = []
    let completed = false
    const subscription = events$.subscribe({
      next: (event) => events.push(event),
      complete: () => (completed = true),
    })
    return { events, subscription, completed: () => completed }
  }

  describe('status', () => {
    it("keeps the server's status", async () => {
      const status: AgentStatus = {
        enabled: true,
        llm: { reachable: true, chat_model: 'chat-model', embedding_model: 'embedding-model', semantic_search: true, location: 'local' },
      }
      http.expectOne(STATUS_URL).flush(status)

      expect(await firstValueFrom(service.status$)).toEqual(status)
    })

    it('keeps whether the server has the agent on at all, which is not the same as the organization having it on', async () => {
      http.expectOne(STATUS_URL).flush({ enabled: false, server_enabled: false, llm: null, message: '' })

      expect(await firstValueFrom(service.status$)).toEqual(expect.objectContaining({ enabled: false, server_enabled: false }))
    })

    it('fetches the status again when asked, which is the status from then on', async () => {
      http.expectOne(STATUS_URL).flush({ enabled: false, server_enabled: false })

      const fresh = firstValueFrom(service.getStatus(1))
      http.expectOne(STATUS_URL).flush({ enabled: true, server_enabled: true })
      await fresh

      expect(await firstValueFrom(service.status$)).toEqual(expect.objectContaining({ enabled: true, server_enabled: true }))
    })

    it('is off, without reporting an error, when the status is unavailable', async () => {
      http.expectOne(STATUS_URL).flush({ message: 'Not found' }, { status: 404, statusText: 'Not Found' })

      expect(await firstValueFrom(service.status$)).toEqual({ enabled: false })
    })
  })

  describe('documents', () => {
    beforeEach(() => {
      http.expectOne(STATUS_URL).flush({ enabled: true })
    })

    it('lists and reindexes the documents of a property', async () => {
      const documents = [{ id: 3, filename: 'audit.pdf', status: 'indexed', chunk_count: 12 }]
      const listed = firstValueFrom(service.listDocuments({ orgId: 1, viewId: 7 }))
      http.expectOne('/api/v4/agent/property_views/7/documents/?organization_id=1').flush({ documents })
      expect(await listed).toEqual(documents as never)

      const reindexed = firstValueFrom(service.reindexDocuments({ orgId: 1, viewId: 7 }))
      const req = http.expectOne('/api/v4/agent/property_views/7/documents/reindex/?organization_id=1')
      expect(req.request.method).toBe('POST')
      req.flush({ queued: 1 }, { status: 202, statusText: 'Accepted' })
      expect(await reindexed).toEqual({ queued: 1 })
      expect(snackBar.success).toHaveBeenCalled()
    })
  })

  describe('example questions of the inventory', () => {
    beforeEach(() => {
      http.expectOne(STATUS_URL).flush({ enabled: true })
    })

    it('are the questions the backend says the properties of the cycle have the data for', () => {
      let questions: string[] | undefined
      service.getInventoryExamples({ orgId: 1, cycleId: 5 }).subscribe((value) => (questions = value))

      const req = http.expectOne(INVENTORY_EXAMPLES_URL)
      expect(req.request.method).toBe('GET')
      req.flush({ questions: ['Which buildings have EUI > 100?'] })

      expect(questions).toEqual(['Which buildings have EUI > 100?'])
    })

    it('are none, without telling the user, when they cannot be fetched', () => {
      let questions: string[] | undefined
      service.getInventoryExamples({ orgId: 1, cycleId: 5 }).subscribe((value) => (questions = value))

      http.expectOne(INVENTORY_EXAMPLES_URL).flush({}, { status: 404, statusText: 'Not Found' })

      expect(questions).toEqual([])
    })
  })

  describe('exporting inconsistencies', () => {
    const EXPORT_URL = '/api/v4/agent/inventory/export_inconsistencies/?organization_id=1'
    const data = { field: 'property_type_2', sets: [{ basis: ['formatting' as const], values: ['Office', 'office'] }], view_ids: null }

    beforeEach(() => {
      http.expectOne(STATUS_URL).flush({ enabled: true })
    })

    it('asks for the properties of the sets of a cycle, as a file', async () => {
      const exported = firstValueFrom(service.exportInconsistencies({ orgId: 1, cycleId: 5, data }))
      const req = http.expectOne(EXPORT_URL)

      expect(req.request.method).toBe('POST')
      expect(req.request.body).toEqual({ cycle_id: 5, ...data })
      expect(req.request.responseType).toBe('blob')
      req.flush(new Blob(['Property View ID\n1'], { type: 'text/csv' }))
      expect(await (await exported).text()).toBe('Property View ID\n1')
    })

    it('shows what went wrong when the file cannot be made', async () => {
      const exported = firstValueFrom(service.exportInconsistencies({ orgId: 1, cycleId: 5, data }))
      http.expectOne(EXPORT_URL).flush(new Blob(['no']), { status: 400, statusText: 'Bad Request' })

      await expect(exported).rejects.toThrow('Error exporting the values')
      expect(errorService.handleError).toHaveBeenCalledWith(expect.anything(), 'Error exporting the values')
    })
  })

  describe('reading', () => {
    beforeEach(() => {
      http.expectOne(STATUS_URL).flush({ enabled: true })
    })

    const posted = async <T>(request$: Promise<T>, url: string, body: unknown, response: unknown) => {
      const req = http.expectOne(url)
      expect(req.request.method).toBe('POST')
      expect(req.request.body).toEqual(body)
      req.flush(response, { status: 202, statusText: 'Accepted' })
      return request$
    }

    it("reads an organization's documents, one document, and its library", async () => {
      const queued = { queued: 2 }
      expect(
        await posted(firstValueFrom(service.readDocuments({ orgId: 1, mode: 'pending' })), '/api/v4/agent/documents/reindex/?organization_id=1', { mode: 'pending' }, queued),
      ).toEqual(queued)
      expect(
        await posted(firstValueFrom(service.readDocument({ orgId: 1, documentId: 41 })), '/api/v4/agent/documents/41/reindex/?organization_id=1', { source: 'document' }, queued),
      ).toEqual(queued)
      expect(
        await posted(
          firstValueFrom(service.readDocument({ orgId: 1, documentId: 41, source: 'building_file' })),
          '/api/v4/agent/documents/41/reindex/?organization_id=1',
          { source: 'building_file' },
          queued,
        ),
      ).toEqual(queued)
      expect(
        await posted(firstValueFrom(service.readLibrary({ orgId: 1, mode: 'all' })), '/api/v4/agent/knowledge/reindex/?organization_id=1', { mode: 'all' }, queued),
      ).toEqual(queued)
      expect(snackBar.success).toHaveBeenCalledTimes(4)
    })

    it('reads every organization, or one, and switches one off, for superusers', async () => {
      const read = { documents: 3, knowledge: 1 }
      expect(await posted(firstValueFrom(service.adminRead({ mode: 'all' })), '/api/v4/agent/admin/reindex/', { mode: 'all' }, read)).toEqual(read)
      expect(
        await posted(firstValueFrom(service.adminRead({ organizationId: 5, mode: 'pending' })), '/api/v4/agent/admin/organizations/5/reindex/', { mode: 'pending' }, read),
      ).toEqual(read)
      await posted(
        firstValueFrom(service.setAdminDisabled({ organizationId: 5, adminDisabled: true })),
        '/api/v4/agent/admin/organizations/5/',
        { admin_disabled: true },
        { enabled: true, admin_disabled: true },
      )
    })

    it("gets the server's setup and tests its model server", async () => {
      const config = firstValueFrom(service.getAdminConfig())
      http.expectOne('/api/v4/agent/admin/config/').flush({ settings: [], llm: { reachable: false, error: 'down' }, embeddings: {} })
      expect((await config).llm.error).toBe('down')

      const steps = [{ step: 'configuration', ok: false, seconds: 0, detail: 'Refusing to send SEED data' }]
      expect(await posted(firstValueFrom(service.testConnection()), '/api/v4/agent/admin/test/', {}, { steps })).toEqual(steps as never)
    })
  })

  describe('asking', () => {
    beforeEach(() => {
      http.expectOne(STATUS_URL).flush({ enabled: true })
    })

    it('posts a question about a property with its history', () => {
      const history = [{ role: 'user' as const, content: 'Hi' }]
      const { subscription } = collect(service.askProperty({ orgId: 1, viewId: 7, question: 'What boiler?', history }))
      const req = http.expectOne(ASK_URL)

      expect(req.request.method).toBe('POST')
      expect(req.request.body).toEqual({ question: 'What boiler?', history })
      expect(req.request.responseType).toBe('text')
      subscription.unsubscribe()
    })

    it('asks for the questions to ask next only when told to', () => {
      const asked = collect(service.askInventory({ orgId: 1, cycleId: 5, question: 'EUI > 100?', history: [], suggest: true }))
      expect(http.expectOne(INVENTORY_ASK_URL).request.body).toEqual({
        question: 'EUI > 100?',
        cycle_id: 5,
        inventory_type: 'properties',
        history: [],
        suggest: true,
      })
      asked.subscription.unsubscribe()

      const plain = collect(service.askInventory({ orgId: 1, cycleId: 5, question: 'EUI > 100?', history: [] }))
      expect(http.expectOne(INVENTORY_ASK_URL).request.body).not.toHaveProperty('suggest')
      plain.subscription.unsubscribe()
    })

    it('posts a question about the properties of a cycle', () => {
      const { subscription } = collect(service.askInventory({ orgId: 1, cycleId: 5, question: 'EUI > 100?', history: [] }))
      const req = http.expectOne(INVENTORY_ASK_URL)

      expect(req.request.body).toEqual({ question: 'EUI > 100?', cycle_id: 5, inventory_type: 'properties', history: [] })
      subscription.unsubscribe()
    })

    it('asks about only the properties of the list when given it', () => {
      const list = { filters: { city_2: { filterType: 'text', type: 'contains', filter: 'Denver' } }, exclude_view_ids: [4] }
      const { subscription } = collect(service.askInventory({ orgId: 1, cycleId: 5, question: 'EUI > 100?', history: [], list }))

      expect(http.expectOne(INVENTORY_ASK_URL).request.body).toEqual({
        question: 'EUI > 100?',
        cycle_id: 5,
        inventory_type: 'properties',
        history: [],
        list,
      })
      subscription.unsubscribe()
    })

    it('posts a request for measures for a property, with whether it is the detailed report as a boolean', () => {
      const advise = (detail?: boolean) => {
        const { subscription } = collect(service.adviseProperty({ orgId: 1, viewId: 7, detail }))
        const req = http.expectOne(ADVISE_URL)
        subscription.unsubscribe()
        return req.request
      }

      expect(advise().method).toBe('POST')
      expect(advise().body).toEqual({ detail: false })
      expect(advise(true).body).toEqual({ detail: true })
      expect(advise(true).responseType).toBe('text')
    })

    it("streams a report with the advisor's findings among its events", () => {
      const { events, completed } = collect(service.adviseProperty({ orgId: 1, viewId: 7 }))
      const req = http.expectOne(ADVISE_URL)
      const advisor: AgentEvent = {
        type: 'advisor',
        property_view_id: 7,
        mode: 'summary',
        assumed_systems: true,
        components: [],
        candidates: [{ name: 'Install advanced metering systems', category: 'Controls', uniformat_code: 'D50', system: 'Electrical', source: 'TKBL' }],
        recorded_measures: [],
        missing: ['Boiler age'],
      }
      const body = [
        line({ type: 'status', text: 'Reviewing systems' }),
        line(advisor),
        line({ type: 'token', text: '## Candidate measures' }),
        // A type the page doesn't know, which doesn't end the report
        '{"type":"future","text":"?"}\n',
        line({ type: 'done', seconds: 2 }),
      ].join('')

      progress(req, body.slice(0, 120))
      req.flush(body)

      expect(events.map((event) => event.type)).toEqual(['status', 'advisor', 'token', 'done'])
      expect(events[1]).toEqual(advisor)
      expect(completed()).toBe(true)
    })

    it('emits each event as its line arrives, even when a line is split across chunks', () => {
      const { events, completed } = collect(service.askProperty({ orgId: 1, viewId: 7, question: 'q', history: [] }))
      const req = http.expectOne(ASK_URL)
      const first = line({ type: 'status', text: 'Searching' })
      const second = line({ type: 'token', text: 'Hello' })
      const third = line({ type: 'done', seconds: 1 })

      progress(req, first + second.slice(0, 10))
      expect(events).toEqual([{ type: 'status', text: 'Searching' }])

      progress(req, first + second + third.slice(0, 5))
      expect(events.map((event) => event.type)).toEqual(['status', 'token'])

      req.flush(first + second + third)
      expect(events.map((event) => event.type)).toEqual(['status', 'token', 'done'])
      expect(completed()).toBe(true)
    })

    it('parses a last line without a newline when the response ends', () => {
      const { events } = collect(service.askProperty({ orgId: 1, viewId: 7, question: 'q', history: [] }))
      const req = http.expectOne(ASK_URL)
      const token = line({ type: 'token', text: 'Hi' })

      progress(req, token)
      req.flush(token + JSON.stringify({ type: 'done' }))

      expect(events).toEqual([{ type: 'token', text: 'Hi' }, { type: 'done' }])
    })

    it('shows the message of a failed response as an error event', () => {
      const { events, completed } = collect(service.askProperty({ orgId: 1, viewId: 7, question: 'q', history: [] }))
      http.expectOne(ASK_URL).flush(JSON.stringify({ status: 'error', message: 'Viewer role required' }), { status: 403, statusText: 'Forbidden' })

      expect(events).toEqual([{ type: 'error', message: 'Viewer role required' }])
      expect(completed()).toBe(true)
    })

    it('shows an error event for a failed response without a message', () => {
      const { events } = collect(service.askProperty({ orgId: 1, viewId: 7, question: 'q', history: [] }))
      http.expectOne(ASK_URL).flush('<html>Bad gateway</html>', { status: 502, statusText: 'Bad Gateway' })

      expect(events).toEqual([{ type: 'error', message: 'The agent could not answer' }])
    })

    it('says the agent is busy when there are too many questions, in its own words', () => {
      const { events } = collect(service.askProperty({ orgId: 1, viewId: 7, question: 'q', history: [] }))
      const body = JSON.stringify({ detail: 'Request was throttled. Expected available in 42 seconds.' })
      http.expectOne(ASK_URL).flush(body, { status: 429, statusText: 'Too Many Requests' })

      expect(events).toEqual([{ type: 'error', message: 'The agent is busy. Try again in a minute' }])
    })

    it('reports a response that ends before the answer does', () => {
      const { events } = collect(service.askProperty({ orgId: 1, viewId: 7, question: 'q', history: [] }))
      http.expectOne(ASK_URL).flush(line({ type: 'token', text: 'Half' }))

      expect(events).toEqual([
        { type: 'token', text: 'Half' },
        { type: 'error', message: 'The answer was interrupted' },
      ])
    })

    it('keeps what follows an answer that is done, such as the questions to ask next', () => {
      const { events, completed } = collect(service.askInventory({ orgId: 1, cycleId: 5, question: 'q', history: [], suggest: true }))
      const req = http.expectOne(INVENTORY_ASK_URL)
      progress(req, line({ type: 'token', text: 'Twelve.' }) + line({ type: 'done' }))
      req.flush(line({ type: 'token', text: 'Twelve.' }) + line({ type: 'done' }) + line({ type: 'suggestions', questions: ['Which have boilers?'] }))

      expect(events.map((event) => event.type)).toEqual(['token', 'done', 'suggestions'])
      expect(completed()).toBe(true)
    })

    it('does not let a stream that fails after the answer is done turn it into an error', () => {
      const { events, completed } = collect(service.askInventory({ orgId: 1, cycleId: 5, question: 'q', history: [], suggest: true }))
      const req = http.expectOne(INVENTORY_ASK_URL)
      progress(req, line({ type: 'token', text: 'Twelve.' }) + line({ type: 'done' }))
      req.error(new ProgressEvent('error'), { status: 0, statusText: 'Unknown Error' })

      expect(events.map((event) => event.type)).toEqual(['token', 'done'])
      expect(completed()).toBe(true)
    })

    it('cancels the request when unsubscribed', () => {
      const { events, subscription } = collect(service.askProperty({ orgId: 1, viewId: 7, question: 'q', history: [] }))
      const req = http.expectOne(ASK_URL)

      subscription.unsubscribe()

      expect(req.cancelled).toBe(true)
      expect(events).toEqual([])
    })
  })
  describe('knowledge base', () => {
    const source = { id: 5, name: 'NYS TRM v13', kind: 'TRM', status: 'pending' } as AgentKnowledgeSource
    const config = { agent: { enabled: true, use_reference_library: true } } as AgentConfig

    beforeEach(() => {
      http.expectOne(STATUS_URL).flush({ enabled: true })
    })

    it('gets the settings and reference library of the organization', async () => {
      const result = firstValueFrom(service.getConfig(1))
      http.expectOne('/api/v4/agent/config/?organization_id=1').flush(config)

      expect(await result).toEqual(config)
    })

    it('gets the map of questions the agent is built and tested against, for the data of the organization', async () => {
      const questionMap = { data: [{ fact: 'meters', has: false }], scopes: [] }
      const result = firstValueFrom(service.getQuestionMap(1))
      const req = http.expectOne('/api/v4/agent/questions/?organization_id=1')
      expect(req.request.method).toBe('GET')
      req.flush(questionMap)

      expect(await result).toEqual(questionMap)
    })

    it('saves only the settings it is given, and then refreshes whether the agent is on', async () => {
      const result = firstValueFrom(service.updateConfig({ orgId: 1, enabled: false }))
      const req = http.expectOne('/api/v4/agent/config/?organization_id=1')
      expect(req.request.method).toBe('PUT')
      expect(req.request.body).toEqual({ enabled: false })
      req.flush(config)

      expect(await result).toEqual(config)
      http.expectOne(STATUS_URL).flush({ enabled: false })
      expect(await firstValueFrom(service.status$)).toEqual({ enabled: false })

      const second = firstValueFrom(service.updateConfig({ orgId: 1, useReferenceLibrary: false }))
      const secondReq = http.expectOne('/api/v4/agent/config/?organization_id=1')
      expect(secondReq.request.body).toEqual({ use_reference_library: false })
      secondReq.flush(config)
      await second
      http.expectOne(STATUS_URL).flush({ enabled: true })
    })

    it("reports an owner's setting that fails, as an error", async () => {
      const result = firstValueFrom(service.updateConfig({ orgId: 1, enabled: true }))
      http.expectOne('/api/v4/agent/config/?organization_id=1').flush({ message: 'Owners only' }, { status: 403, statusText: 'Forbidden' })

      await expect(result).rejects.toThrow(new Error('Error saving agent settings'))
      expect(errorService.handleError).toHaveBeenCalled()
    })

    it('adds the default libraries by their keys', async () => {
      const result = firstValueFrom(service.addDefaultKnowledge({ orgId: 1, keys: ['tkbl', 'nys-trm-v13'] }))
      const req = http.expectOne('/api/v4/agent/knowledge/defaults/?organization_id=1')
      expect(req.request.method).toBe('POST')
      expect(req.request.body).toEqual({ keys: ['tkbl', 'nys-trm-v13'] })
      req.flush({ queued: [source], skipped: [] }, { status: 202, statusText: 'Accepted' })

      expect(await result).toEqual({ queued: [source], skipped: [] })
      expect(snackBar.success).toHaveBeenCalledExactlyOnceWith('Indexing started')
    })

    it('says when the default libraries were already added', async () => {
      const result = firstValueFrom(service.addDefaultKnowledge({ orgId: 1, keys: ['tkbl'] }))
      http.expectOne('/api/v4/agent/knowledge/defaults/?organization_id=1').flush({ queued: [], skipped: ['tkbl'] }, { status: 202, statusText: 'Accepted' })
      await result

      expect(snackBar.success).toHaveBeenCalledExactlyOnceWith('Already added')
    })

    it('uploads a file as a form with its kind, and its name if it has one', async () => {
      const file = new File(['content'], 'trm.pdf', { type: 'application/pdf' })
      const events: HttpEventType[] = []
      const result = lastValueFrom(service.uploadKnowledge({ orgId: 1, file, kind: 'trm', name: 'My TRM' }))
      service.uploadKnowledge({ orgId: 1, file, kind: 'trm' }).subscribe((event) => events.push(event.type))

      const [named, unnamed] = http.match('/api/v4/agent/knowledge/upload/?organization_id=1')
      const form = named.request.body as FormData
      expect(named.request.method).toBe('POST')
      expect((form.get('file') as File).name).toBe('trm.pdf')
      expect(form.get('kind')).toBe('trm')
      expect(form.get('name')).toBe('My TRM')
      expect((unnamed.request.body as FormData).has('name')).toBe(false)
      expect(named.request.reportUploadProgress).toBe(true)

      unnamed.event({ type: HttpEventType.UploadProgress, loaded: 4, total: 8 })
      unnamed.flush(source, { status: 201, statusText: 'Created' })
      expect(events).toContain(HttpEventType.UploadProgress)

      named.flush(source, { status: 201, statusText: 'Created' })
      const last = await result
      expect(last.type).toBe(HttpEventType.Response)
      expect((last as { body: AgentKnowledgeSource }).body).toEqual(source)
    })

    it("doesn't report an upload that fails, so the dialog can show its message", async () => {
      const file = new File(['content'], 'bad.exe')
      const result = lastValueFrom(service.uploadKnowledge({ orgId: 1, file, kind: 'other' }))
      http
        .expectOne('/api/v4/agent/knowledge/upload/?organization_id=1')
        .flush({ status: 'error', message: 'Unsupported file type' }, { status: 400, statusText: 'Bad Request' })

      await expect(result).rejects.toBeDefined()
      expect(errorService.handleError).not.toHaveBeenCalled()
    })

    it('deletes and reindexes a source', async () => {
      const deleted = firstValueFrom(service.deleteKnowledge({ orgId: 1, sourceId: 5 }))
      const deleteReq = http.expectOne('/api/v4/agent/knowledge/5/?organization_id=1')
      expect(deleteReq.request.method).toBe('DELETE')
      deleteReq.flush(null, { status: 204, statusText: 'No Content' })
      await deleted

      const reindexed = firstValueFrom(service.reindexKnowledge({ orgId: 1, sourceId: 5 }))
      const reindexReq = http.expectOne('/api/v4/agent/knowledge/5/reindex/?organization_id=1')
      expect(reindexReq.request.method).toBe('POST')
      reindexReq.flush(source, { status: 202, statusText: 'Accepted' })
      expect(await reindexed).toEqual(source)
    })

    it('gets every organization usage without an organization', async () => {
      const usage = { organizations: [], totals: {}, embedding_model: null }
      const result = firstValueFrom(service.getAdminUsage())
      http.expectOne('/api/v4/agent/admin/usage/').flush(usage)

      expect(await result).toEqual(usage as never)
    })

    it('gets the tokens spent in a number of days, or all time without one', async () => {
      const usage = { period: { days: 30, since: null }, totals: {}, organizations: [], users: [], features: [] }
      const days = firstValueFrom(service.getTokenUsage(30))
      http.expectOne('/api/v4/agent/admin/token_usage/?days=30').flush(usage)
      expect(await days).toEqual(usage as never)

      const allTime = firstValueFrom(service.getTokenUsage(null))
      http.expectOne('/api/v4/agent/admin/token_usage/').flush(usage)
      expect(await allTime).toEqual(usage as never)
    })

    it('reports why the token usage could not be loaded', async () => {
      const result = firstValueFrom(service.getTokenUsage(7))
      http.expectOne('/api/v4/agent/admin/token_usage/?days=7').flush({}, { status: 404, statusText: 'Not Found' })

      await expect(result).rejects.toThrow(new Error('Error fetching agent token usage'))
      expect(errorService.handleError).toHaveBeenCalled()
    })
  })
})

describe('AgentService when the user moves to another organization', () => {
  it('keeps the status of the organization the user is in, not a late reply for the one left', async () => {
    const org$ = new BehaviorSubject(1)
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: UserService, useValue: { currentOrganizationId$: org$ } },
        { provide: ErrorService, useValue: {} },
        { provide: SnackBarService, useValue: {} },
      ],
    })
    const service = TestBed.inject(AgentService)
    const http = TestBed.inject(HttpTestingController)
    http.expectOne(STATUS_URL).flush({ enabled: true, server_enabled: true })

    // As after saving the settings, which asks for the status again without waiting for it
    service.getStatus(1).subscribe()
    const late = http.expectOne(STATUS_URL)
    org$.next(2)
    http.expectOne('/api/v4/agent/status/?organization_id=2').flush({ enabled: false, server_enabled: true })
    late.flush({ enabled: true, server_enabled: true })

    expect(await firstValueFrom(service.status$)).toEqual({ enabled: false, server_enabled: true })
    http.verify()
  })
})
