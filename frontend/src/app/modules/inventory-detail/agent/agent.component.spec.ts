import type { ComponentFixture } from '@angular/core/testing'
import { fakeAsync, TestBed, tick } from '@angular/core/testing'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { By } from '@angular/platform-browser'
import type { ParamMap } from '@angular/router'
import { ActivatedRoute, convertToParamMap, provideRouter, Router } from '@angular/router'
import { BehaviorSubject, of, Subject } from 'rxjs'
import type { AgentDocument, AgentEvent } from '@seed/api'
import { AgentService, OrganizationService, UserService } from '@seed/api'
import { AgentChatComponent } from '@seed/components'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { AgentComponent } from './agent.component'

const document = (id: number, status: AgentDocument['status']): AgentDocument => ({
  id,
  source: 'document',
  filename: `file-${id}.pdf`,
  file_type: 'pdf',
  created: '2026-01-01T00:00:00Z',
  status,
  chunk_count: status === 'indexed' ? 3 : 0,
  indexed_at: null,
  error: null,
})

describe('AgentComponent documents', () => {
  let agentService: jasmine.SpyObj<AgentService>
  let router: jasmine.SpyObj<Router>

  const create = (type = 'properties') => {
    const route = { parent: { paramMap: of(convertToParamMap({ id: '7', type })) } }
    TestBed.configureTestingModule({
      providers: [
        { provide: AgentService, useValue: agentService },
        { provide: ActivatedRoute, useValue: route },
        { provide: OrganizationService, useValue: { getViewDisplayField: () => of('Building A') } },
        { provide: Router, useValue: router },
        { provide: UserService, useValue: { currentOrganizationId$: of(1) } },
      ],
    })
    return TestBed.runInInjectionContext(() => new AgentComponent())
  }

  beforeEach(() => {
    agentService = jasmine.createSpyObj<AgentService>('AgentService', ['listDocuments', 'reindexDocuments', 'askProperty'], {
      status$: of({ enabled: true }),
    })
    router = jasmine.createSpyObj<Router>('Router', ['navigate'])
  })

  it("lists the property's documents", fakeAsync(() => {
    agentService.listDocuments.and.returnValue(of([document(1, 'indexed'), document(2, 'unsupported')]))
    const component = create()

    component.ngOnInit()
    tick(0)

    expect(agentService.listDocuments).toHaveBeenCalledOnceWith({ orgId: 1, viewId: 7 })
    expect(component.documents().map(({ id }) => id)).toEqual([1, 2])
    expect(component.documentsLoaded()).toBeTrue()
    expect(component.hasIndexedDocuments()).toBeTrue()
    component.ngOnDestroy()
  }))

  it('offers what the owner left on: the advice without typed questions, or the reverse', fakeAsync(() => {
    const features = { property_questions: false, inventory_questions: true, efficiency_advice: true }
    agentService = jasmine.createSpyObj<AgentService>('AgentService', ['listDocuments', 'reindexDocuments', 'askProperty'], {
      status$: of({ enabled: true, features }),
    })
    agentService.listDocuments.and.returnValue(of<AgentDocument[]>([]))
    let component = create()
    expect(component.canAsk()).toBeFalse()
    expect(component.chatActions().length).toBe(2)

    TestBed.resetTestingModule()
    agentService = jasmine.createSpyObj<AgentService>('AgentService', ['listDocuments', 'reindexDocuments', 'askProperty'], {
      status$: of({ enabled: true, features: { ...features, property_questions: true, efficiency_advice: false } }),
    })
    component = create()
    expect(component.canAsk()).toBeTrue()
    expect(component.chatActions()).toEqual([])
  }))

  it('lists them again until none are pending', fakeAsync(() => {
    agentService.listDocuments.and.returnValues(of([document(1, 'pending')]), of([document(1, 'pending')]), of([document(1, 'indexed')]))
    const component = create()

    component.ngOnInit()
    tick(0)
    expect(agentService.listDocuments).toHaveBeenCalledTimes(1)
    expect(component.hasIndexedDocuments()).toBeFalse()

    tick(5000)
    expect(agentService.listDocuments).toHaveBeenCalledTimes(2)
    tick(5000)
    expect(agentService.listDocuments).toHaveBeenCalledTimes(3)
    expect(component.hasIndexedDocuments()).toBeTrue()

    // Nothing is pending, so it stops
    tick(60_000)
    expect(agentService.listDocuments).toHaveBeenCalledTimes(3)
    component.ngOnDestroy()
  }))

  it('stops listing them when the page closes', fakeAsync(() => {
    agentService.listDocuments.and.returnValue(of([document(1, 'pending')]))
    const component = create()
    component.ngOnInit()
    tick(5000)
    expect(agentService.listDocuments).toHaveBeenCalledTimes(2)

    component.ngOnDestroy()
    tick(60_000)

    expect(agentService.listDocuments).toHaveBeenCalledTimes(2)
  }))

  it('reindexes, and then lists the documents again', fakeAsync(() => {
    agentService.listDocuments.and.returnValues(of([document(1, 'failed')]), of([document(1, 'indexed')]))
    agentService.reindexDocuments.and.returnValue(of({ queued: 1 }))
    const component = create()
    component.ngOnInit()
    tick(0)

    component.reindex()
    tick(0)

    expect(agentService.reindexDocuments).toHaveBeenCalledOnceWith({ orgId: 1, viewId: 7 })
    expect(agentService.listDocuments).toHaveBeenCalledTimes(2)
    expect(component.documents()[0].status).toBe('indexed')
    expect(component.reindexing()).toBeFalse()
    component.ngOnDestroy()
  }))

  it('leaves for the detail page when it is not for a property', fakeAsync(() => {
    agentService.listDocuments.and.returnValue(of<AgentDocument[]>([]))
    const component = create('taxlots')

    component.ngOnInit()
    tick(0)

    expect(router.navigate).toHaveBeenCalledWith(['/', 'taxlots', 7])
    component.ngOnDestroy()
  }))
})

describe('AgentComponent conversation', () => {
  const REPORT = 'Recommend energy efficiency measures'
  let fixture: ComponentFixture<AgentComponent>
  let params$: BehaviorSubject<ParamMap>
  let agentService: jasmine.SpyObj<AgentService>
  // The streams of the answers asked for, in order, which a test sends events to
  let streams: Subject<AgentEvent>[]

  const element = () => fixture.nativeElement as HTMLElement
  const chat = () => fixture.debugElement.query(By.directive(AgentChatComponent)).componentInstance as AgentChatComponent
  const reportButton = () => [...element().querySelectorAll('button')].find((item) => item.textContent.trim() === REPORT)
  const stream = () => {
    const next = new Subject<AgentEvent>()
    streams.push(next)
    return next
  }
  const showProperty = (id: number) => {
    params$.next(convertToParamMap({ id: `${id}`, type: 'properties' }))
    fixture.detectChanges()
    tick(0)
    fixture.detectChanges()
  }
  const answer = (...events: AgentEvent[]) => {
    for (const event of events) streams.at(-1).next(event)
    fixture.detectChanges()
  }

  // Opens the page of property 7, whose documents are indexed
  const open = () => {
    fixture = TestBed.createComponent(AgentComponent)
    fixture.detectChanges()
    tick(0)
    fixture.detectChanges()
  }

  beforeEach(async () => {
    streams = []
    params$ = new BehaviorSubject(convertToParamMap({ id: '7', type: 'properties' }))
    agentService = jasmine.createSpyObj<AgentService>('AgentService', ['listDocuments', 'reindexDocuments', 'askProperty', 'adviseProperty'], {
      status$: of({ enabled: true }),
    })
    agentService.listDocuments.and.callFake(() => of([document(1, 'indexed')]))
    agentService.askProperty.and.callFake(() => stream())
    agentService.adviseProperty.and.callFake(() => stream())
    await TestBed.configureTestingModule({
      imports: [AgentComponent, MatIconTestingModule, getTranslocoTestingModule()],
      providers: [
        provideRouter([]),
        { provide: AgentService, useValue: agentService },
        // The page and its children read the route, and the parent's parameters are what change between properties
        { provide: ActivatedRoute, useValue: { snapshot: { paramMap: convertToParamMap({ type: 'properties' }) }, parent: { paramMap: params$ } } },
        { provide: OrganizationService, useValue: { getViewDisplayField: () => of('Building') } },
        { provide: UserService, useValue: { currentOrganizationId$: of(1) } },
      ],
    }).compileComponents()
  })

  it('resets the conversation when the property changes', fakeAsync(() => {
    open()
    chat().send('What boiler is in building 7?')
    answer({ type: 'token', text: 'A gas boiler in building 7.' }, { type: 'done' })
    reportButton().click()
    fixture.detectChanges()
    answer({ type: 'token', text: '## Candidate measures for building 7' }, { type: 'done' })
    chat().question.setValue('A question not sent yet')
    expect(chat().messages().length).toBe(4)
    expect(agentService.adviseProperty).toHaveBeenCalledOnceWith({ orgId: 1, viewId: 7, detail: false })

    showProperty(8)

    // The conversation is empty, and nothing of it is on the page
    expect(chat().messages()).toEqual([])
    expect(chat().streaming()).toBeFalse()
    expect(chat().question.value).toBe('')
    expect(element().textContent).not.toContain('building 7')
    expect(agentService.listDocuments).toHaveBeenCalledWith({ orgId: 1, viewId: 8 })

    // The next question is for the current property, and has no history
    chat().send('What boiler is in building 8?')
    expect(agentService.askProperty.calls.mostRecent().args[0]).toEqual({
      orgId: 1,
      viewId: 8,
      question: 'What boiler is in building 8?',
      history: [],
    })
    answer({ type: 'done' })

    // As is the report
    reportButton().click()
    expect(agentService.adviseProperty.calls.mostRecent().args[0]).toEqual({ orgId: 1, viewId: 8, detail: false })
  }))

  it("ignores events of the previous property's stream", fakeAsync(() => {
    open()
    chat().send('What boiler is in building 7?')
    const old = streams[0]
    old.next({ type: 'token', text: 'A gas boiler' })
    fixture.detectChanges()
    expect(old.observed).toBeTrue()
    expect(chat().messages()[1].text).toBe('A gas boiler')

    showProperty(8)
    expect(old.observed).toBeFalse()

    old.next({ type: 'token', text: ' in building 7 LEAKED' })
    old.next({ type: 'done' })
    fixture.detectChanges()

    expect(chat().messages()).toEqual([])
    expect(chat().streaming()).toBeFalse()
    expect(element().textContent).not.toContain('LEAKED')
    expect(element().textContent).not.toContain('gas boiler')
  }))
})
