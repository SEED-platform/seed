import { TestBed } from '@angular/core/testing'
import { MatDialog } from '@angular/material/dialog'
import { ActivatedRoute, convertToParamMap, Router } from '@angular/router'
import { of } from 'rxjs'
import { ColumnService, CycleService, InventoryService, OrganizationService, UserService } from '@seed/api'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { InventoryCreateComponent } from './inventory-create.component'

describe('InventoryCreateComponent', () => {
  const createInventory = vi.fn(() => of({ status: 'success', view_id: 7 }))
  const navigate = vi.fn()

  const setup = (ali_id: number) => {
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        { provide: ActivatedRoute, useValue: { snapshot: { paramMap: convertToParamMap({ type: 'properties' }) } } },
        {
          provide: ColumnService,
          useValue: {
            propertyColumns$: of([
              { id: 1, table_name: 'PropertyState', column_name: 'city', display_name: 'City' },
              { id: 2, table_name: 'TaxLotState', column_name: 'zoning', display_name: 'Zoning (Tax Lot)', is_extra_data: true },
            ]),
          },
        },
        { provide: CycleService, useValue: { getCycles: vi.fn(), cycles$: of([{ id: 5, name: '2026' }]) } },
        { provide: InventoryService, useValue: { getColumnListProfiles: () => of([]), createInventory } },
        { provide: MatDialog, useValue: { open: () => ({ afterClosed: () => of(true) }) } },
        { provide: Router, useValue: { navigate } },
        {
          provide: OrganizationService,
          useValue: {
            accessLevelTree$: of({ accessLevelNames: ['Root', 'Campus', 'Building'] }),
            accessLevelInstancesByDepth$: of({ 0: [{ id: 1, name: 'Root' }], 1: [{ id: 2, name: 'East' }], 2: [{ id: 3, name: 'Library' }] }),
            getMatchingCriteriaColumns: () => of({ PropertyState: [], TaxLotState: [] }),
          },
        },
        { provide: UserService, useValue: { currentOrganizationId$: of(1), currentUser$: of({ ali_id }) } },
      ],
    })
    const component = TestBed.runInInjectionContext(() => new InventoryCreateComponent())
    component.ngOnInit()
    return component
  }

  it.each([
    ['the top', 1, { access_level: 'Root', access_level_instance: 1, cycle: 5 }],
    ['a lower level', 2, { access_level: 'Campus', access_level_instance: 2, cycle: 5 }],
  ])('suggests the highest access level that a user at %s can create records in', (_name, aliId, expected) => {
    expect(setup(aliId).configForm.value).toEqual(expected)
  })
  it.each([
    ['only the property', '', {}],
    ['the property and its tax lot together', 'R1', { related_state: { extra_data: { zoning: 'R1' } } }],
  ])('creates %s in one request', (_name, zoning, related) => {
    createInventory.mockClear()
    const component = setup(1)
    component.changeProfile(null)
    for (const column of component.columns) {
      component.addColumn()
      component.rows.at(-1).ctrl.setValue(column)
    }
    component.rows[0].value = 'Denver'
    component.rows[1].value = zoning

    component.save()

    expect(createInventory).toHaveBeenCalledExactlyOnceWith(
      { access_level_instance_id: 1, cycle_id: 5, state: { city: 'Denver', extra_data: {} }, ...related },
      'properties',
    )
    expect(navigate).toHaveBeenLastCalledWith(['/properties', 7])
  })
})
