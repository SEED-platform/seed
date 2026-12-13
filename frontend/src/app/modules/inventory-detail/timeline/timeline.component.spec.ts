import { HttpClient } from '@angular/common/http'
import { Component, Input } from '@angular/core'
import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { ActivatedRoute, convertToParamMap } from '@angular/router'
import { of } from 'rxjs'
import { CycleService, InventoryService, OrganizationService } from '@seed/api'
import { PageComponent } from '@seed/components'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { TimelineComponent } from './timeline.component'
import type { TimelineEvent } from './timeline.types'

@Component({ selector: 'seed-page', template: '<ng-content></ng-content>' })
class PageStubComponent {
  @Input() config: unknown
}

describe('TimelineComponent', () => {
  let fixture: ComponentFixture<TimelineComponent>

  const note: TimelineEvent = {
    id: 1,
    cycle: 2,
    cycle_end_date: '2023-12-31',
    modified: '2023-06-01T10:00:00Z',
    user_id: null,
    event_type: 'NoteEvent',
    note: { id: 1, text: 'Replaced the boiler', updated: '2023-06-01T10:00:00Z' },
  }

  const create = (events: TimelineEvent[]) => {
    TestBed.overrideComponent(TimelineComponent, { remove: { imports: [PageComponent] }, add: { imports: [PageStubComponent] } })
    TestBed.configureTestingModule({
      imports: [MatIconTestingModule, getTranslocoTestingModule({ '{{count}} cycle(s)': '{{count}} cycle(s)' })],
      providers: [
        { provide: ActivatedRoute, useValue: { parent: { snapshot: { paramMap: convertToParamMap({ id: '6', type: 'properties' }) } } } },
        { provide: CycleService, useValue: { cycles$: of([{ id: 2, name: '2023 Calendar Year' }]) } },
        { provide: HttpClient, useValue: { get: () => of({ status: 'success', data: events }) } },
        { provide: InventoryService, useValue: { getView: () => of({ property: { id: 6 } }) } },
        { provide: OrganizationService, useValue: { currentOrganization$: of({ org_id: 1 }), getOrganizationUsers: () => of([]) } },
      ],
    })
    fixture = TestBed.createComponent(TimelineComponent)
    fixture.detectChanges()
  }

  const element = () => fixture.nativeElement as HTMLElement

  it('shows an inlay box, like the other detail pages, when there are no events', () => {
    create([])

    const notFound = element().querySelector('seed-not-found')
    expect(notFound.textContent).toContain('No Timeline Events Found')
    // Nothing to count or sort
    expect(element().textContent).not.toContain('cycle(s)')
    expect(element().querySelector('button')).toBeNull()
  })

  it('shows the cycles and their sort control when there are events', () => {
    create([note])

    expect(element().querySelector('seed-not-found')).toBeNull()
    expect(element().textContent).toContain('1 cycle(s)')
    expect(element().textContent).toContain('2023 Calendar Year')
    expect(element().querySelector('button').textContent).toContain('Newest to Oldest')
  })
})
