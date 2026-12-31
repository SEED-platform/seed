import { provideHttpClient } from '@angular/common/http'
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing'
import { TestBed } from '@angular/core/testing'
import { NEVER } from 'rxjs'
import { ErrorService } from '@seed/services'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { UserService } from '../user'
import { LabelService } from './label.service'

describe('LabelService', () => {
  it("gets which of an inventory type's records have each label", () => {
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: UserService, useValue: { currentOrganizationId$: NEVER } },
        { provide: ErrorService, useValue: {} },
        { provide: SnackBarService, useValue: {} },
      ],
    })
    const http = TestBed.inject(HttpTestingController)
    const service = TestBed.inject(LabelService)

    for (const type of ['properties', 'taxlots'] as const) {
      service.getInventoryLabels(1, [5], 2, type).subscribe()
      const { request } = http.expectOne(`/api/v3/${type}/labels/?organization_id=1&cycle_id=2`)
      expect([request.method, request.body]).toEqual(['POST', { selected: [5] }])
    }
    http.verify()
  })
})
