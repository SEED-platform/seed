import type { Provider } from '@angular/core'
import { TestBed } from '@angular/core/testing'
import { MatDialog } from '@angular/material/dialog'
import type { ParamMap } from '@angular/router'
import { ActivatedRoute, convertToParamMap } from '@angular/router'
import { TranslocoService } from '@jsverse/transloco'
import { NEVER, of, Subject } from 'rxjs'
import type { InventoryGroup, Meter } from '@seed/api'
import { CycleService, DatasetService, GroupsService, InventoryService, MeterService, OrganizationService, UserService } from '@seed/api'
import { ConfigService } from '@seed/services'
import type { ViewResponse } from 'app/modules/inventory/inventory.types'
import { MetersComponent } from './meters.component'

describe('MetersComponent', () => {
  let getView: ReturnType<typeof vi.fn>
  let listForInventory: ReturnType<typeof vi.fn>
  let paramMap$: Subject<ParamMap>

  const createComponent = (overrides: Provider[] = []) => {
    TestBed.configureTestingModule({
      providers: [
        { provide: ActivatedRoute, useValue: { parent: { paramMap: paramMap$ } } },
        { provide: ConfigService, useValue: { gridTheme$: NEVER } },
        { provide: CycleService, useValue: { cycles$: NEVER } },
        { provide: DatasetService, useValue: { datasets$: NEVER } },
        { provide: GroupsService, useValue: { groups$: NEVER, listForInventory } },
        { provide: InventoryService, useValue: { getView } },
        { provide: MatDialog, useValue: {} },
        { provide: MeterService, useValue: { list: vi.fn(), listReadings: vi.fn(), meters$: NEVER, meterReadings$: NEVER } },
        { provide: OrganizationService, useValue: { getViewDisplayField: () => NEVER } },
        { provide: TranslocoService, useValue: { translate: (key: string) => key } },
        { provide: UserService, useValue: { currentOrganizationId$: of(1) } },
        ...overrides,
      ],
    })
    return TestBed.runInInjectionContext(() => new MetersComponent())
  }

  const view = (propertyId: number) => ({ property: { id: propertyId } }) as ViewResponse

  beforeEach(() => {
    getView = vi.fn().mockName('getView')
    listForInventory = vi.fn().mockName('listForInventory')
    paramMap$ = new Subject<ParamMap>()
  })

  it('loads the groups of the property, not of a property whose ID happens to equal the view ID', () => {
    getView.mockReturnValue(of(view(42)))
    const component = createComponent()

    component.ngOnInit()
    paramMap$.next(convertToParamMap({ id: '7' }))

    expect(getView).toHaveBeenCalledExactlyOnceWith(1, 7, 'properties')
    expect(listForInventory).toHaveBeenCalledExactlyOnceWith(1, [42], 'properties')
    component.ngOnDestroy()
  })

  it('ignores a slower response for the previous view', () => {
    const viewA$ = new Subject<ViewResponse>()
    getView.mockReturnValueOnce(viewA$).mockReturnValueOnce(of(view(43)))
    const component = createComponent()

    component.ngOnInit()
    paramMap$.next(convertToParamMap({ id: '7' }))
    paramMap$.next(convertToParamMap({ id: '8' }))
    viewA$.next(view(42))

    expect(getView).toHaveBeenNthCalledWith(2, 1, 8, 'properties')
    expect(listForInventory).toHaveBeenCalledExactlyOnceWith(1, [43], 'properties')
    expect(component.view.property.id).toBe(43)
    component.ngOnDestroy()
  })

  it('rebuilds the meter grid when the groups arrive after the meters', () => {
    getView.mockReturnValue(of(view(42)))
    const groups$ = new Subject<InventoryGroup[]>()
    const meters$ = new Subject<Meter[]>()
    const component = createComponent([
      { provide: GroupsService, useValue: { groups$, listForInventory } },
      { provide: MeterService, useValue: { list: vi.fn(), listReadings: vi.fn(), meters$, meterReadings$: NEVER } },
    ])

    component.ngOnInit()
    paramMap$.next(convertToParamMap({ id: '7' }))
    meters$.next([{ id: 1, config: { direction: 'Imported', service_id: 5 } } as unknown as Meter])
    expect(component.meterData[0].service).toBeFalsy()

    groups$.next([{ id: 3, systems: [{ services: [{ id: 5, name: 'Heating' }] }] } as unknown as InventoryGroup])

    expect(component.meterData[0].service).toBe('Heating')
    component.ngOnDestroy()
  })
})
