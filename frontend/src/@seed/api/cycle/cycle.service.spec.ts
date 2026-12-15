import { provideHttpClient } from '@angular/common/http'
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing'
import { TestBed } from '@angular/core/testing'
import { Subject } from 'rxjs'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { UserService } from '../user'
import { CycleService } from './cycle.service'
import type { Cycle } from './cycle.types'

describe('CycleService', () => {
  let http: HttpTestingController
  let service: CycleService
  let orgId$: Subject<number>
  let cycles: Cycle[]

  const cyclesOf = (orgId: number) => [{ id: orgId * 10, name: `Cycle of organization ${orgId}` }] as Cycle[]
  const requestsFor = (orgId: number) => http.match(`/api/v3/cycles/?organization_id=${orgId}`)

  beforeEach(() => {
    orgId$ = new Subject<number>()
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: SnackBarService, useValue: {} },
        { provide: UserService, useValue: { currentOrganizationId$: orgId$ } },
      ],
    })
    http = TestBed.inject(HttpTestingController)
    service = TestBed.inject(CycleService)
    service.cycles$.subscribe((value) => (cycles = value))
  })

  afterEach(() => {
    http.verify()
  })

  it('loads the cycles of the current organization', () => {
    orgId$.next(1)
    requestsFor(1)[0].flush({ cycles: cyclesOf(1) })

    expect(cycles).toEqual(cyclesOf(1))
  })

  it('ignores the cycles of an organization that is no longer current', () => {
    orgId$.next(1)
    orgId$.next(2)
    orgId$.next(1)
    const [, latest] = requestsFor(1)
    const [stale] = requestsFor(2)

    latest.flush({ cycles: cyclesOf(1) })
    stale.flush({ cycles: cyclesOf(2) })

    expect(cycles).toEqual(cyclesOf(1))
  })
})
