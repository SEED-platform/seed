import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import type { Cycle } from '@seed/api'
import { ConfigSelectorComponent } from './config-selector.component'

describe('ConfigSelectorComponent', () => {
  let fixture: ComponentFixture<ConfigSelectorComponent>

  const cyclesOf = (orgId: number) => [1, 2].map((i) => ({ id: orgId * 10 + i, name: `Cycle ${orgId}-${i}` }) as Cycle)
  const show = async (inputs: { items: Cycle[]; selectedId: number }) => {
    for (const [name, value] of Object.entries(inputs)) {
      fixture.componentRef.setInput(name, value)
    }
    fixture.detectChanges()
    await fixture.whenStable()
    fixture.detectChanges()
    return (fixture.nativeElement as HTMLElement).querySelector('mat-select').textContent.trim()
  }

  beforeEach(() => {
    fixture = TestBed.createComponent(ConfigSelectorComponent)
  })

  it("shows the selected item, including when another organization's items replace them", async () => {
    expect(await show({ items: cyclesOf(1), selectedId: 11 })).toBe('Cycle 1-1')
    expect(await show({ items: cyclesOf(2), selectedId: 21 })).toBe('Cycle 2-1')
  })
})
