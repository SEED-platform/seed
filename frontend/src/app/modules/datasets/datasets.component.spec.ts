import { TestBed } from '@angular/core/testing'
import { MatDialog } from '@angular/material/dialog'
import { ActivatedRoute, convertToParamMap, Router } from '@angular/router'
import { BehaviorSubject, of, ReplaySubject } from 'rxjs'
import type { Mock } from 'vitest'
import type { Dataset } from '@seed/api'
import { CycleService, DatasetService, UserService } from '@seed/api'
import { ConfigService } from '@seed/services'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { DatasetsComponent } from './datasets.component'

describe('DatasetsComponent', () => {
  let datasets$: ReplaySubject<Dataset[]>
  let listResponse$: ReplaySubject<Dataset[]>
  let datasetsLoadError$: BehaviorSubject<boolean>
  let list: Mock

  const setup = async () => {
    datasets$ = new ReplaySubject<Dataset[]>(1)
    listResponse$ = new ReplaySubject<Dataset[]>(1)
    datasetsLoadError$ = new BehaviorSubject(false)
    list = vi.fn().mockName('list').mockReturnValue(listResponse$)
    await TestBed.configureTestingModule({
      imports: [DatasetsComponent, getTranslocoTestingModule()],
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

    expect(list).toHaveBeenCalledExactlyOnceWith(1)
    expect(component.loading).toBe(true)

    listResponse$.next([])

    expect(component.loading).toBe(false)
    expect(component.loadError).toBe(false)
    expect(component.datasets).toEqual([])
    fixture.destroy()
  })

  it('shows the error state when the list request fails, and reloads on retry', async () => {
    const fixture = await setup()
    const component = fixture.componentInstance

    datasetsLoadError$.next(true)

    expect(component.loadError).toBe(true)
    expect(component.loading).toBe(false)

    component.loadDatasets()

    expect(list).toHaveBeenCalledTimes(2)
    expect(component.loadError).toBe(false)
    expect(component.loading).toBe(true)
    fixture.destroy()
  })

  it('does not finish loading on a cached dataset emission before the fresh list response', async () => {
    const fixture = await setup()
    const component = fixture.componentInstance

    datasets$.next([{ id: 1, name: 'Previous organization', importfiles: [] } as Dataset])
    expect(component.loading).toBe(true)
    expect(component.datasets[0].name).toBe('Previous organization')

    listResponse$.next([{ id: 2, name: 'Current organization', importfiles: [] } as Dataset])

    expect(component.loading).toBe(false)
    expect(component.datasets.map(({ name }) => name)).toEqual(['Current organization'])
    fixture.destroy()
  })
})
