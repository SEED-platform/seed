import { ElementRef } from '@angular/core'
import { TestBed } from '@angular/core/testing'
import { ActivatedRoute, convertToParamMap } from '@angular/router'
import { BehaviorSubject, of } from 'rxjs'
import { GroupsService, MeterTypesService, OrganizationService } from '@seed/api'
import { ConfigService } from '@seed/services'
import { GroupDetailLayoutComponent } from '../group-detail-layout.component'
import { GroupDashboardComponent } from './dashboard.component'

describe('GroupDashboardComponent', () => {
  let component: GroupDashboardComponent
  let scheme$: BehaviorSubject<'dark' | 'light'>
  let canvas: HTMLCanvasElement

  beforeEach(() => {
    scheme$ = new BehaviorSubject<'dark' | 'light'>('light')
    TestBed.configureTestingModule({
      providers: [
        { provide: ActivatedRoute, useValue: { parent: { snapshot: { paramMap: convertToParamMap({ groupId: '1' }) } } } },
        { provide: ConfigService, useValue: { scheme$ } },
        { provide: GroupDetailLayoutComponent, useValue: {} },
        { provide: GroupsService, useValue: {} },
        { provide: MeterTypesService, useValue: {} },
        { provide: OrganizationService, useValue: { currentOrganization$: of(null) } },
      ],
    })
    component = TestBed.runInInjectionContext(() => new GroupDashboardComponent())

    canvas = document.createElement('canvas')
    canvas.style.setProperty('--seed-text-default', '#1e293b')
    canvas.style.setProperty('--seed-text-secondary', '#64748b')
    document.body.append(canvas)
    component.sankeyCanvas = new ElementRef(canvas)
  })

  afterEach(() => {
    component.ngOnDestroy()
    canvas.remove()
  })

  it('redraws the chart with the theme colors when the scheme changes', () => {
    const dataset: Record<string, unknown> = {}
    const update = vi.fn()
    Object.assign(component, { _chart: { data: { datasets: [dataset] }, update, destroy: vi.fn() } })
    component.ngOnInit()

    expect(dataset).toEqual({ borderColor: '#64748b', color: '#1e293b' })

    canvas.style.setProperty('--seed-text-default', '#fff')
    canvas.style.setProperty('--seed-text-secondary', '#94a3b8')
    scheme$.next('dark')

    expect(dataset).toEqual({ borderColor: '#94a3b8', color: '#fff' })
    expect(update).toHaveBeenCalledTimes(2)
  })
})
