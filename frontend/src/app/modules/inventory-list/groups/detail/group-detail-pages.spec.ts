import { Component, Input } from '@angular/core'
import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { ActivatedRoute, convertToParamMap } from '@angular/router'
import { NEVER, of } from 'rxjs'
import type { GroupMeter } from '@seed/api'
import { GroupsService, OrganizationService } from '@seed/api'
import { PageComponent } from '@seed/components'
import { ConfigService } from '@seed/services'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { GroupDetailLayoutComponent } from './group-detail-layout.component'
import { GroupMapComponent } from './map/map.component'
import { GroupMetersComponent } from './meters/meters.component'
import { GroupPropertiesComponent } from './properties/properties.component'

@Component({ selector: 'seed-page', template: '<ng-content></ng-content>' })
class PageStubComponent {
  @Input() config: Record<string, unknown>
  @Input() padded: unknown
}

@Component({ selector: 'seed-inventory', template: '' })
class InventoryStubComponent {
  @Input() groupId: number
}

@Component({ selector: 'seed-inventory-list-map', template: '' })
class MapStubComponent {
  @Input() groupId: number
}

describe('Group pages', () => {
  const breadcrumbs = [{ label: 'Groups', link: '/properties/groups' }, { label: 'Office Buildings', translate: false }]
  const getMeters = vi.fn()

  const header = (fixture: ComponentFixture<unknown>) =>
    fixture.debugElement.query((element) => element.name === 'seed-page').componentInstance as PageStubComponent

  beforeEach(() => {
    getMeters.mockReset()
    TestBed.overrideComponent(GroupMapComponent, { set: { imports: [MapStubComponent, PageStubComponent] } })
    TestBed.overrideComponent(GroupPropertiesComponent, { set: { imports: [InventoryStubComponent, PageStubComponent] } })
    TestBed.overrideComponent(GroupMetersComponent, { remove: { imports: [PageComponent] }, add: { imports: [PageStubComponent] } })
    TestBed.configureTestingModule({
      imports: [MatIconTestingModule, getTranslocoTestingModule()],
      providers: [
        {
          provide: ActivatedRoute,
          useValue: { parent: { snapshot: { paramMap: convertToParamMap({ groupId: '3' }) } }, pathFromRoot: [] },
        },
        { provide: ConfigService, useValue: { gridTheme$: NEVER } },
        { provide: GroupDetailLayoutComponent, useValue: { breadcrumbs } },
        { provide: GroupsService, useValue: { getMeters, getMeterUsage: () => of({ readings: [], column_defs: [] }) } },
        { provide: OrganizationService, useValue: { currentOrganization$: of({ org_id: 1 }) } },
      ],
    })
  })

  for (const { component, title } of [
    { component: GroupMapComponent, title: 'Map' },
    { component: GroupPropertiesComponent, title: 'Properties' },
  ]) {
    it(`gives the ${title} page a header like the group's other pages`, () => {
      const fixture = TestBed.createComponent<GroupMapComponent | GroupPropertiesComponent>(component)
      fixture.detectChanges()

      expect(header(fixture).config).toMatchObject({ title, breadcrumbs, sideNavToggle: true })
    })
  }

  for (const { name, meters, titles } of [
    { name: 'hides the readings when the group has no meters', meters: [], titles: ['Meters'] },
    { name: 'shows the readings when the group has meters', meters: [{ id: 1, type: 'Electric' }], titles: ['Meters', 'Readings'] },
  ]) {
    it(name, () => {
      getMeters.mockReturnValue(of(meters as GroupMeter[]))
      const fixture = TestBed.createComponent(GroupMetersComponent)
      fixture.detectChanges()

      const headings = [...(fixture.nativeElement as HTMLElement).querySelectorAll('seed-card h3')]
      expect(headings.map((heading) => heading.textContent.trim())).toEqual(titles)
    })
  }
})
