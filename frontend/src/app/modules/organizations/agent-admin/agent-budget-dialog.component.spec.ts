import { TestBed } from '@angular/core/testing'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import type { MockedObject } from 'vitest'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { AgentBudgetDialogComponent } from './agent-budget-dialog.component'

describe('AgentBudgetDialogComponent', () => {
  let dialogRef: MockedObject<MatDialogRef<AgentBudgetDialogComponent, number | null>>

  const create = (budget: number | null) => {
    dialogRef = { close: vi.fn().mockName('MatDialogRef.close') } as unknown as MockedObject<
      MatDialogRef<AgentBudgetDialogComponent, number | null>
    >
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        { provide: MAT_DIALOG_DATA, useValue: { name: 'Acme', budget } },
        { provide: MatDialogRef, useValue: dialogRef },
      ],
    })
    return TestBed.runInInjectionContext(() => new AgentBudgetDialogComponent())
  }

  it('closes with the new budget, in whole tokens', () => {
    const component = create(1000)
    component.budget.setValue(250_000)
    component.save()
    expect(dialogRef.close).toHaveBeenCalledExactlyOnceWith(250_000)
  })

  it('closes with no limit when the budget is cleared', () => {
    const component = create(1000)
    component.budget.setValue(null)
    component.save()
    expect(dialogRef.close).toHaveBeenCalledExactlyOnceWith(null)
  })

  it('refuses a negative budget, and closes with nothing when cancelled', () => {
    const component = create(null)
    component.budget.setValue(-5)
    component.save()
    expect(dialogRef.close).not.toHaveBeenCalled()
    component.cancel()
    expect(dialogRef.close).toHaveBeenCalledExactlyOnceWith()
  })
})
