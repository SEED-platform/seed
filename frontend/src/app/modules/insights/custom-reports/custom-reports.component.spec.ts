import { TestBed } from '@angular/core/testing'
import { ActivatedRoute, Router } from '@angular/router'
import { BehaviorSubject, NEVER } from 'rxjs'
import type { UserAuth } from '@seed/api'
import { ColumnService, CustomReportService, CycleService, FilterGroupService, UserService } from '@seed/api'
import { ConfigService } from '@seed/services'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { CustomReportsComponent } from './custom-reports.component'

describe('CustomReportsComponent', () => {
  it('keeps up with the permissions, e.g., after joining an organization', () => {
    const auth$ = new BehaviorSubject<UserAuth>({})
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        { provide: ActivatedRoute, useValue: { paramMap: NEVER } },
        { provide: ColumnService, useValue: { propertyColumns$: NEVER, taxLotColumns$: NEVER } },
        { provide: ConfigService, useValue: { scheme$: NEVER } },
        { provide: CustomReportService, useValue: { customReports$: NEVER } },
        { provide: CycleService, useValue: { cycles$: NEVER } },
        { provide: FilterGroupService, useValue: { filterGroups$: NEVER } },
        { provide: Router, useValue: {} },
        { provide: UserService, useValue: { auth$, currentOrganizationId$: NEVER } },
      ],
    })
    const component = TestBed.runInInjectionContext(() => new CustomReportsComponent())
    component.ngOnInit()
    expect(component.auth).toEqual({})

    auth$.next({ requires_member: true })
    expect(component.auth).toEqual({ requires_member: true })
    component.ngOnDestroy()
  })
})
