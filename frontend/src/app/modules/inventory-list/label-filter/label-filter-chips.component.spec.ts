import { TestBed } from '@angular/core/testing'
import type { Label } from '@seed/api'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { LabelFilterChipsComponent } from './label-filter-chips.component'
import { toggleLabel } from './label-selections'

describe('LabelFilterChipsComponent', () => {
  it('moves focus to the next badge when one is removed, or to the last one', async () => {
    TestBed.configureTestingModule({ imports: [LabelFilterChipsComponent, getTranslocoTestingModule()] })
    const fixture = TestBed.createComponent(LabelFilterChipsComponent)
    const host = fixture.nativeElement as HTMLElement
    // Attached, so that its elements can have focus
    document.body.append(host)
    let selections = { andLabels: [1, 2, 3], orLabels: [], excludeLabels: [] }
    fixture.componentRef.setInput('labels', [
      { id: 1, name: 'One' },
      { id: 2, name: 'Two' },
      { id: 3, name: 'Three' },
    ] as Label[])
    fixture.componentRef.setInput('selections', selections)
    fixture.componentInstance.removed.subscribe(({ id, operator }) => {
      selections = toggleLabel(selections, id, operator)
      fixture.componentRef.setInput('selections', selections)
    })
    fixture.autoDetectChanges()
    await fixture.whenStable()

    const removeAt = async (index: number) => {
      host.querySelectorAll('button')[index].click()
      await fixture.whenStable()
      return document.activeElement.closest('span')?.textContent
    }
    expect(await removeAt(1)).toContain('Three')
    expect(await removeAt(1)).toContain('One')
    fixture.destroy()
  })
})
