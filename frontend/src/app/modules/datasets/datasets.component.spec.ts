import { TestBed } from '@angular/core/testing'
import { MatDialog } from '@angular/material/dialog'
import { ActivatedRoute, convertToParamMap, Router } from '@angular/router'
import { BehaviorSubject, of, ReplaySubject } from 'rxjs'
import type { Dataset } from '@seed/api'
import { CycleService, DatasetService, UserService } from '@seed/api'
import { ConfigService } from '@seed/services'
import { DatasetsComponent } from './datasets.component'

describe('DatasetsComponent', () => {
  let datasets$: ReplaySubject<Dataset[]>
  let listResponse$: ReplaySubject<Dataset[]>
  let datasetsLoadError$: BehaviorSubject<boolean>
  let list: jasmine.Spy

  const setup = async () => {
    datasets$ = new ReplaySubject<Dataset[]>(1)
    listResponse$ = new ReplaySubject<Dataset[]>(1)
    datasetsLoadError$ = new BehaviorSubject(false)
    list = jasmine.createSpy('list').and.returnValue(listResponse$)
    await TestBed.configureTestingModule({
      imports: [DatasetsComponent],
      providers: [
        { provide: ActivatedRoute, useValue: { snapshot: { queryParamMap: convertToParamMap({}) } } },
        { provide: ConfigService, useValue: { gridTheme$: of(null) } },
        { provide: CycleService, useValue: { cycles$: of([]) } },
        { provide: DatasetService, useValue: { datasets$, datasetsLoadError$, list } },
        { provide: MatDialog, useValue: {} },
        { provide: Router, useValue: {} },
        { provide: UserService, useValue: { currentOrganizationId$: of(1) } },
      ],
    })
      .overrideComponent(DatasetsComponent, { set: { template: '', imports: [] } })
      .compileComponents()
    const fixture = TestBed.createComponent(DatasetsComponent)
    fixture.detectChanges()
    return fixture
  }

  it('is loading until the dataset list arrives, then shows the (empty) list', async () => {
    const fixture = await setup()
    const component = fixture.componentInstance

    expect(list).toHaveBeenCalledOnceWith(1)
    expect(component.loading).toBeTrue()

    listResponse$.next([])

    expect(component.loading).toBeFalse()
    expect(component.loadError).toBeFalse()
    expect(component.datasets).toEqual([])
    fixture.destroy()
  })

  it('shows the error state when the list request fails, and reloads on retry', async () => {
    const fixture = await setup()
    const component = fixture.componentInstance

    datasetsLoadError$.next(true)

    expect(component.loadError).toBeTrue()
    expect(component.loading).toBeFalse()

    component.loadDatasets()

    expect(list).toHaveBeenCalledTimes(2)
    expect(component.loadError).toBeFalse()
    expect(component.loading).toBeTrue()
    fixture.destroy()
  })

  it('does not finish loading on a cached dataset emission before the fresh list response', async () => {
    const fixture = await setup()
    const component = fixture.componentInstance

    datasets$.next([{ id: 1, name: 'Previous organization', importfiles: [] } as Dataset])
    expect(component.loading).toBeTrue()
    expect(component.datasets[0].name).toBe('Previous organization')

    listResponse$.next([{ id: 2, name: 'Current organization', importfiles: [] } as Dataset])

    expect(component.loading).toBeFalse()
    expect(component.datasets.map(({ name }) => name)).toEqual(['Current organization'])
    fixture.destroy()
  })
})
