import { fakeAsync, TestBed, tick } from '@angular/core/testing'
import { ActivatedRoute, convertToParamMap, Router } from '@angular/router'
import { of } from 'rxjs'
import type { AgentDocument } from '@seed/api'
import { AgentService, OrganizationService, UserService } from '@seed/api'
import { AgentComponent } from './agent.component'

const document = (id: number, status: AgentDocument['status']): AgentDocument => ({
  id,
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
