import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import type { Label, LabelSelections } from '@seed/api'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { LabelFilterComponent } from './label-filter.component'
import { NO_LABEL_SELECTIONS, toggleLabel } from './label-selections'

describe('LabelFilterComponent', () => {
  let fixture: ComponentFixture<LabelFilterComponent>
  let emitted: LabelSelections[]
  const host = () => fixture.nativeElement as HTMLElement
  const button = () => host().querySelector<HTMLButtonElement>('button[aria-expanded]')
  const panel = () => document.querySelector<HTMLElement>('.cdk-overlay-pane')
  const searchBox = () => document.querySelector<HTMLInputElement>('input[type=text]')
  const names = () => [...document.querySelectorAll('[data-label-id]')].map((name) => name.textContent.trim())
  const open = async () => {
    button().click()
    await fixture.whenStable()
  }

  beforeEach(async () => {
    TestBed.configureTestingModule({ imports: [LabelFilterComponent, getTranslocoTestingModule()] })
    fixture = TestBed.createComponent(LabelFilterComponent)
    // Attached, so that its elements can have focus
    document.body.append(host())
    fixture.componentRef.setInput('labels', [
      { id: 1, name: 'Compliant', color: 'green' },
      { id: 2, name: 'Violation', color: 'red' },
    ] as Label[])
    fixture.componentRef.setInput('selections', NO_LABEL_SELECTIONS)
    emitted = []
    fixture.componentInstance.selectionsChange.subscribe((selections) => emitted.push(selections))
    fixture.autoDetectChanges()
    await fixture.whenStable()
  })

  afterEach(() => {
    fixture.destroy()
  })

  it('fills its icon in the primary color once labels are selected', async () => {
    const icon = host().querySelector('mat-icon')
    expect([icon.getAttribute('fontIcon'), icon.classList.contains('text-primary!')]).toEqual(['label_outline', false])

    fixture.componentRef.setInput('selections', { ...NO_LABEL_SELECTIONS, orLabels: [2] })
    await fixture.whenStable()
    expect([icon.getAttribute('fontIcon'), icon.classList.contains('text-primary!')]).toEqual(['label', true])
  })

  it('emits the selections with the label that was checked', async () => {
    await open()
    // The second label's third checkbox
    panel().querySelectorAll<HTMLInputElement>('input[type=checkbox]')[5].click()
    expect(emitted).toEqual([{ andLabels: [], orLabels: [], excludeLabels: [2] }])
  })

  it('opens with the search box focused, and lists only the labels that match it', async () => {
    await open()
    expect(document.activeElement).toBe(searchBox())
    expect(names()).toEqual(['Compliant', 'Violation'])

    searchBox().value = ' VIOL'
    searchBox().dispatchEvent(new Event('input'))
    await fixture.whenStable()
    expect(names()).toEqual(['Violation'])

    searchBox().value = 'nothing'
    searchBox().dispatchEvent(new Event('input'))
    await fixture.whenStable()
    expect(names()).toEqual([])
    expect(panel().textContent).toContain('No labels found')
  })

  it('closes on a click outside it, but not on one inside, and clears the search', async () => {
    await open()
    searchBox().value = 'viol'
    searchBox().dispatchEvent(new Event('input'))
    searchBox().click()
    await fixture.whenStable()
    expect(searchBox()).not.toBeNull()

    document.body.click()
    await fixture.whenStable()
    expect(searchBox()).toBeNull()

    await open()
    expect(names()).toEqual(['Compliant', 'Violation'])

    button().click()
    await fixture.whenStable()
    expect(searchBox()).toBeNull()
  })

  it('closes on Escape, which returns focus to the button', async () => {
    await open()
    // The overlay reads the key's code, which the constructor's options deprecate
    const escape = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })
    Object.defineProperty(escape, 'keyCode', { value: 27 })
    searchBox().dispatchEvent(escape)
    await fixture.whenStable()
    expect(searchBox()).toBeNull()
    expect(document.activeElement).toBe(button())
  })

  it('selects a label for one operator at a time, and clears it when chosen again', () => {
    const and = toggleLabel(NO_LABEL_SELECTIONS, 1, 'and')
    expect(and).toEqual({ andLabels: [1], orLabels: [], excludeLabels: [] })
    const or = toggleLabel(and, 1, 'or')
    expect(or).toEqual({ andLabels: [], orLabels: [1], excludeLabels: [] })
    expect(toggleLabel(or, 1, 'or')).toEqual(NO_LABEL_SELECTIONS)
  })
})
