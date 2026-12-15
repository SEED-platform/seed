import { provideHttpClient } from '@angular/common/http'
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing'
import { TestBed } from '@angular/core/testing'
import { Subject } from 'rxjs'
import { ErrorService } from '@seed/services/error/error.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { UserService } from '../user'
import { ColumnService } from './column.service'
import type { Column } from './column.types'

describe('ColumnService organization context', () => {
  let service: ColumnService
  let http: HttpTestingController
  let organizationId$: Subject<number>

  const url = (inventoryType: string, organizationId: number) =>
    `/api/v3/columns/?inventory_type=${inventoryType}&display_units=true&organization_id=${organizationId}`

  beforeEach(() => {
    organizationId$ = new Subject<number>()
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: UserService, useValue: { currentOrganizationId$: organizationId$ } },
        { provide: ErrorService, useValue: {} },
      ],
    })
    service = TestBed.inject(ColumnService)
    http = TestBed.inject(HttpTestingController)
  })

  afterEach(() => {
    http.verify()
    organizationId$.complete()
  })

  for (const inventoryType of ['property', 'taxlot']) {
    it(`does not publish ${inventoryType} columns when the organization changes during a fetch`, () => {
      const published: Column[][] = []
      const columns$ = inventoryType === 'property' ? service.propertyColumns$ : service.taxLotColumns$
      columns$.subscribe((columns) => published.push(columns))
      const currentColumns = [{ id: 2, organization_id: 2 }] as Column[]

      organizationId$.next(1)
      const oldRequests = http.match((request) => request.url.includes('organization_id=1'))
      organizationId$.next(2)
      http.expectOne(url('property', 2)).flush({ columns: currentColumns })
      http.expectOne(url('taxlot', 2)).flush({ columns: currentColumns })
      for (const request of oldRequests) {
        request.flush({ columns: [{ id: 1, organization_id: 1 }] })
      }

      expect(published).toEqual([currentColumns])
    })

    it(`returns a late ${inventoryType} save refresh without publishing it to the active organization`, () => {
      const published: Column[][] = []
      const columns$ = inventoryType === 'property' ? service.propertyColumns$ : service.taxLotColumns$
      columns$.subscribe((columns) => published.push(columns))
      const currentColumns = [{ id: 2, organization_id: 2 }] as Column[]
      const oldColumns = [{ id: 1, organization_id: 1 }] as Column[]

      organizationId$.next(2)
      http.expectOne(url('property', 2)).flush({ columns: currentColumns })
      http.expectOne(url('taxlot', 2)).flush({ columns: currentColumns })
      const refresh$ = inventoryType === 'property' ? service.getPropertyColumns(1) : service.getTaxLotColumns(1)
      let refreshed: Column[]
      refresh$.subscribe((columns) => {
        refreshed = columns
      })
      http.expectOne(url(inventoryType, 1)).flush({ columns: oldColumns })

      expect(refreshed).toEqual(oldColumns)
      expect(published).toEqual([currentColumns])
    })
  }
})
