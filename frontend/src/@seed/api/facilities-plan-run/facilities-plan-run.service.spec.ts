import { provideHttpClient } from '@angular/common/http'
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing'
import { TestBed } from '@angular/core/testing'
import { Subject } from 'rxjs'
import { ErrorService } from '@seed/services'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { OrganizationService } from '../organization'
import { FacilitiesPlanRunService } from './facilities-plan-run.service'

describe('FacilitiesPlanRunService', () => {
  it('lists the runs again when the organization reloads, e.g., after an access level instance is renamed', () => {
    const currentOrganization$ = new Subject<{ org_id: number }>()
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: OrganizationService, useValue: { currentOrganization$ } },
        { provide: ErrorService, useValue: {} },
        { provide: SnackBarService, useValue: {} },
      ],
    })
    const http = TestBed.inject(HttpTestingController)
    const names: string[] = []
    TestBed.inject(FacilitiesPlanRunService).facilitiesPlanRuns$.subscribe(([run]) => {
      if (run) names.push(run.ali_name)
    })

    for (const ali_name of ['North', 'South']) {
      currentOrganization$.next({ org_id: 7 })
      http.expectOne('/api/v3/facilities_plan_runs/?organization_id=7').flush({ data: [{ id: 1, ali_name }] })
    }

    expect(names).toEqual(['North', 'South'])

    // The previous organization's runs are ignored if they arrive after a switch
    currentOrganization$.next({ org_id: 7 })
    currentOrganization$.next({ org_id: 8 })
    http.expectOne('/api/v3/facilities_plan_runs/?organization_id=8').flush({ data: [{ id: 2, ali_name: 'Campus' }] })
    http.expectOne('/api/v3/facilities_plan_runs/?organization_id=7').flush({ data: [{ id: 1, ali_name: 'South' }] })

    expect(names).toEqual(['North', 'South', 'Campus'])
    http.verify()
  })
})
