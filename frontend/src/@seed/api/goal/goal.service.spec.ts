import { provideHttpClient } from '@angular/common/http'
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing'
import { TestBed } from '@angular/core/testing'
import { of, Subject } from 'rxjs'
import { OrganizationService } from '@seed/api/organization'
import { ErrorService } from '@seed/services'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { GoalService } from './goal.service'
import type { Goal } from './goal.types'

describe('GoalService', () => {
  it("ignores the previous organization's goals that arrive after a switch", () => {
    const currentOrganization$ = new Subject<{ org_id: number }>()
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: ErrorService, useValue: {} },
        { provide: OrganizationService, useValue: { currentOrganization$ } },
        { provide: SnackBarService, useValue: {} },
      ],
    })
    const service = TestBed.inject(GoalService)
    const http = TestBed.inject(HttpTestingController)
    let goals: Goal[]
    service.goals$.subscribe((value) => (goals = value))
    currentOrganization$.next({ org_id: 2 })
    currentOrganization$.next({ org_id: 3 })

    http.expectOne('/api/v3/goals/?organization_id=3').flush({ goals: [{ id: 30 }] })
    http.expectOne('/api/v3/goals/?organization_id=2').flush({ goals: [{ id: 20 }] })

    expect(goals.map(({ id }) => id)).toEqual([30])
  })

  it('keeps an edited goal in the goals, e.g., for when it is selected again', () => {
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        { provide: ErrorService, useValue: {} },
        { provide: OrganizationService, useValue: { currentOrganization$: of({ org_id: 2 }) } },
        { provide: SnackBarService, useValue: {} },
      ],
    })
    const service = TestBed.inject(GoalService)
    const http = TestBed.inject(HttpTestingController)
    const [goal, otherGoal] = [1, 2].map((id) => ({ id, name: `Goal ${id}`, partner_note: 'Old note' }) as Goal)
    http.expectOne('/api/v3/goals/?organization_id=2').flush({ goals: [goal, otherGoal] })
    let goals: Goal[]
    service.goals$.subscribe((value) => (goals = value))

    const edited = { ...goal, partner_note: 'New note' }
    service.editGoal(1, { partner_note: 'New note' }, 2).subscribe()
    http.expectOne('/api/v3/goals/1/?organization_id=2').flush(edited)

    expect(goals).toEqual([edited, otherGoal])
    http.verify()
  })
})
