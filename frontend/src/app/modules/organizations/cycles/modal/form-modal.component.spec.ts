import { TestBed } from '@angular/core/testing'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { of } from 'rxjs'
import { CycleService } from '@seed/api'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { FormModalComponent } from './form-modal.component'

describe('FormModalComponent (cycle)', () => {
  const cycle = { id: 3, name: '2025', start: '2025-01-01', end: '2026-01-01' }
  let put: ReturnType<typeof vi.fn>

  const render = async () => {
    put = vi.fn().mockName('put').mockReturnValue(of({}))
    await TestBed.configureTestingModule({
      imports: [FormModalComponent, getTranslocoTestingModule()],
      providers: [
        { provide: MAT_DIALOG_DATA, useValue: { cycle, orgId: 1, existingNames: ['2025'] } },
        { provide: MatDialogRef, useValue: { afterOpened: () => of(undefined), close: vi.fn().mockName('close') } },
        { provide: CycleService, useValue: { put } },
      ],
    }).compileComponents()
    const fixture = TestBed.createComponent(FormModalComponent)
    fixture.detectChanges()
    await fixture.whenStable()
    const inputs = [...(fixture.nativeElement as HTMLElement).querySelectorAll<HTMLInputElement>('.mat-datepicker-input')]
    return { component: fixture.componentInstance, inputs }
  }
  const saved = () => (vi.mocked(put).mock.lastCall[0] as { data: unknown }).data

  it("shows the cycle's own days in every time zone, and saves them unchanged", async () => {
    const { component, inputs } = await render()
    expect(inputs.map(({ value }) => value)).toEqual(['1/1/2025', '1/1/2026'])

    component.onSubmit()
    expect(saved()).toEqual({ name: '2025', start: '2025-01-01', end: '2026-01-01' })
  })

  it('saves the day that was entered', async () => {
    const { component, inputs } = await render()
    inputs[1].value = '6/30/2026'
    inputs[1].dispatchEvent(new Event('input'))

    component.onSubmit()
    expect(saved()).toEqual({ name: '2025', start: '2025-01-01', end: '2026-06-30' })
  })
})
