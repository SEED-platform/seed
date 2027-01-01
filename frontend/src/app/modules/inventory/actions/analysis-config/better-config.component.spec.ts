import { TestBed } from '@angular/core/testing'
import type { Cycle } from '@seed/api'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { BetterConfigComponent } from './better-config.component'

describe('BetterConfigComponent', () => {
  const render = async (cycles: Partial<Cycle>[]) => {
    await TestBed.configureTestingModule({ imports: [BetterConfigComponent, getTranslocoTestingModule()] }).compileComponents()
    const fixture = TestBed.createComponent(BetterConfigComponent)
    fixture.componentRef.setInput('cycles', cycles)
    fixture.detectChanges()
    fixture.componentInstance.form.patchValue({ select_meters: 'date_range' })
    fixture.detectChanges()
    await fixture.whenStable()
    const inputs = [...(fixture.nativeElement as HTMLElement).querySelectorAll<HTMLInputElement>('.mat-datepicker-input')]
    return inputs.map(({ value }) => value)
  }

  it("starts the date range at the cycle's own days in every time zone", async () => {
    expect(await render([{ id: 3, start: '2025-01-01', end: '2026-01-01' }])).toEqual(['1/1/2025', '1/1/2026'])
  })

  it('starts empty without a cycle', async () => {
    expect(await render([])).toEqual(['', ''])
  })
})
