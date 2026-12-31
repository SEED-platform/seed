import { HttpClient } from '@angular/common/http'
import { Component, Input } from '@angular/core'
import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { ActivatedRoute, convertToParamMap } from '@angular/router'
import { BehaviorSubject, of, Subject, throwError } from 'rxjs'
import type { Cycle } from '@seed/api'
import { CycleService, InventoryService, OrganizationService, UserService } from '@seed/api'
import { PageComponent } from '@seed/components'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { TimelineComponent } from './timeline.component'
import type { TimelineEvent, TimelineEventsResponse } from './timeline.types'

@Component({ selector: 'seed-page', template: '<ng-content></ng-content>' })
class PageStubComponent {
  @Input() config: unknown
}

describe('TimelineComponent', () => {
  let fixture: ComponentFixture<TimelineComponent>
  let cycles$: BehaviorSubject<Cycle[]>
  let orgId$: BehaviorSubject<number>
  const httpGet = vi.fn()
  const getView = vi.fn()
  const getOrganizationUsers = vi.fn()
  const alert = vi.fn()

  const cycles = [{ id: 2, name: '2023 Calendar Year' }] as Cycle[]
  const note: TimelineEvent = {
    id: 1,
    cycle: 2,
    cycle_end_date: '2023-12-31',
    modified: '2023-06-01T10:00:00Z',
    user_id: null,
    event_type: 'NoteEvent',
    note: { id: 1, text: 'Replaced the boiler', updated: '2023-06-01T10:00:00Z' },
  }

  const response = (events: TimelineEvent[]): TimelineEventsResponse => ({ status: 'success', data: events })
  const failure = () => throwError(() => new Error('Server error'))
  // Like HttpClient, complete after the response
  const respond = (request$: Subject<TimelineEventsResponse>, events: TimelineEvent[]) => {
    request$.next(response(events))
    request$.complete()
    fixture.detectChanges()
  }

  const create = () => {
    fixture = TestBed.createComponent(TimelineComponent)
    fixture.detectChanges()
  }

  const element = () => fixture.nativeElement as HTMLElement
  const notFoundText = () => element().querySelector('seed-not-found')?.textContent.trim()
  const progressBar = () => element().querySelector('mat-progress-bar')

  beforeEach(() => {
    cycles$ = new BehaviorSubject(cycles)
    orgId$ = new BehaviorSubject(1)
    httpGet.mockReset().mockReturnValue(of(response([note])))
    getView.mockReset().mockReturnValue(of({ property: { id: 6 } }))
    getOrganizationUsers.mockReset().mockReturnValue(of([]))
    alert.mockReset()

    TestBed.overrideComponent(TimelineComponent, { remove: { imports: [PageComponent] }, add: { imports: [PageStubComponent] } })
    TestBed.configureTestingModule({
      imports: [MatIconTestingModule, getTranslocoTestingModule({ '{{count}} cycle': '{{count}} cycle', '{{count}} cycles': '{{count}} cycles' })],
      providers: [
        { provide: ActivatedRoute, useValue: { parent: { snapshot: { paramMap: convertToParamMap({ id: '6', type: 'properties' }) } } } },
        { provide: CycleService, useValue: { cycles$ } },
        { provide: HttpClient, useValue: { get: httpGet } },
        { provide: InventoryService, useValue: { getView } },
        { provide: OrganizationService, useValue: { getOrganizationUsers, getViewDisplayField: () => of('Building 1') } },
        { provide: SnackBarService, useValue: { alert } },
        { provide: UserService, useValue: { currentOrganizationId$: orgId$ } },
      ],
    })
  })

  it('shows an inlay box, like the other detail pages, when there are no events', () => {
    httpGet.mockReturnValue(of(response([])))
    create()

    expect(notFoundText()).toBe('No Timeline Events Found')
    // Nothing to count or sort
    expect(element().textContent).not.toContain('1 cycle')
    expect(element().querySelector('button')).toBeNull()
  })

  it('shows the cycles and their sort control when there are events', () => {
    create()

    expect(notFoundText()).toBeUndefined()
    expect(element().textContent).toContain('1 cycle')
    expect(element().textContent).not.toContain('1 cycles')
    expect(element().textContent).toContain('2023 Calendar Year')
    expect(element().querySelector('button').textContent).toContain('Newest to Oldest')
  })

  it('shows only the progress bar until the events arrive', () => {
    const events$ = new Subject<TimelineEventsResponse>()
    httpGet.mockReturnValue(events$)
    create()

    expect(progressBar()).not.toBeNull()
    expect(notFoundText()).toBeUndefined()
    expect(element().querySelector('button')).toBeNull()

    respond(events$, [note])

    expect(progressBar()).toBeNull()
    expect(element().textContent).toContain('1 cycle')
  })

  it('names the cycles when they load after the events', () => {
    cycles$.next([])
    create()
    expect(element().textContent).not.toContain('2023 Calendar Year')

    cycles$.next(cycles)
    fixture.detectChanges()

    expect(element().textContent).toContain('2023 Calendar Year')
  })

  it('reports an events failure instead of loading forever or claiming there are no events', () => {
    httpGet.mockReturnValue(failure())
    create()

    expect(progressBar()).toBeNull()
    expect(notFoundText()).toBe('There was a problem loading timeline events')
    expect(alert).toHaveBeenCalledExactlyOnceWith('Error fetching timeline events')
  })

  it('stops loading when the property cannot be fetched', () => {
    // InventoryService already showed the error
    getView.mockReturnValue(failure())
    create()

    expect(progressBar()).toBeNull()
    expect(notFoundText()).toBe('There was a problem loading timeline events')
    expect(httpGet).not.toHaveBeenCalled()
    expect(alert).not.toHaveBeenCalled()
  })

  it('still shows the events when the users cannot be fetched', () => {
    getOrganizationUsers.mockReturnValue(failure())
    create()

    expect(progressBar()).toBeNull()
    expect(element().textContent).toContain('1 cycle')
  })

  it('replaces the timeline when the organization changes, ignoring the earlier response', () => {
    create()
    const first$ = new Subject<TimelineEventsResponse>()
    const second$ = new Subject<TimelineEventsResponse>()

    httpGet.mockReturnValue(first$)
    orgId$.next(2)
    fixture.detectChanges()
    // The previous organization's events are gone while loading
    expect(element().textContent).not.toContain('1 cycle')
    expect(progressBar()).not.toBeNull()

    httpGet.mockReturnValue(second$)
    orgId$.next(3)
    fixture.detectChanges()
    expect(first$.observed).toBe(false)
    expect(progressBar()).not.toBeNull()

    respond(second$, [])
    expect(notFoundText()).toBe('No Timeline Events Found')
    expect(httpGet).toHaveBeenLastCalledWith('/api/v3/properties/6/events/', { params: { organization_id: 3 } })
  })

  it('recovers from a failure when the organization changes', () => {
    httpGet.mockReturnValue(failure())
    create()

    httpGet.mockReturnValue(of(response([note])))
    orgId$.next(2)
    fixture.detectChanges()

    expect(notFoundText()).toBeUndefined()
    expect(element().textContent).toContain('1 cycle')
  })

  it('stops loading once it is destroyed', () => {
    const events$ = new Subject<TimelineEventsResponse>()
    httpGet.mockReturnValue(events$)
    create()

    fixture.destroy()
    expect(events$.observed).toBe(false)
    expect(cycles$.observed).toBe(false)

    orgId$.next(2)
    expect(getView).toHaveBeenCalledTimes(1)
  })
})
