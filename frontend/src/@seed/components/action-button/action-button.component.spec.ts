import { TestBed } from '@angular/core/testing'
import type { CellClickedEvent, ICellRendererParams } from 'ag-grid-community'
import { ActionButtonComponent } from './action-button.component'
import { actionButtons, ActionButtonsCellComponent, clickedAction, type GridAction } from './action-buttons-cell.component'

const button = (element: HTMLElement) => element.querySelector('button')

describe('ActionButtonComponent', () => {
  const render = (inputs: Record<string, unknown>) => {
    const fixture = TestBed.createComponent(ActionButtonComponent)
    for (const [name, value] of Object.entries(inputs)) fixture.componentRef.setInput(name, value)
    fixture.detectChanges()
    return fixture
  }

  it('shows the icon for its action, named by its label', () => {
    const fixture = render({ action: 'delete', label: 'Delete cycle' })
    const pressed = vi.fn()
    fixture.componentInstance.pressed.subscribe(pressed)
    const element = button(fixture.nativeElement as HTMLElement)
    element.click()

    expect(element.getAttribute('aria-label')).toBe('Delete cycle')
    expect(element.querySelector('mat-icon').getAttribute('data-mat-icon-name')).toBe('trash')
    expect(element.classList).not.toContain('seed-icon-button-compact')
    expect(pressed).toHaveBeenCalledOnce()
  })

  it('does nothing when disabled', () => {
    const fixture = render({ action: 'save', label: 'Save', compact: true, disabled: true })
    const pressed = vi.fn()
    fixture.componentInstance.pressed.subscribe(pressed)
    const element = button(fixture.nativeElement as HTMLElement)
    element.click()

    expect(element.disabled).toBe(true)
    expect(element.classList).toContain('seed-icon-button-compact')
    expect(pressed).not.toHaveBeenCalled()
  })
})

describe('actionButtons', () => {
  const colDef = actionButtons<{ editable: boolean }>(({ editable }) => [
    { action: 'delete', label: 'Delete' },
    ...(editable ? [{ action: 'edit', label: 'Edit' } as const] : []),
  ])
  const actionsFor = (data?: { editable: boolean }) =>
    (colDef.cellRendererParams as (params: { data?: { editable: boolean } }) => { actions: GridAction[] })({ data })

  it("shows a row's actions in the standard order, whatever order they're given in", () => {
    const fixture = TestBed.createComponent(ActionButtonsCellComponent)
    fixture.componentInstance.agInit(actionsFor({ editable: true }) as ICellRendererParams & { actions: GridAction[] })
    fixture.detectChanges()
    const labels = () => [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')].map((el) => el.getAttribute('aria-label'))
    expect(labels()).toEqual(['Edit', 'Delete'])

    fixture.componentInstance.refresh(actionsFor({ editable: false }) as ICellRendererParams & { actions: GridAction[] })
    fixture.detectChanges()
    expect(labels()).toEqual(['Delete'])
  })

  it('shows none in a row without data', () => {
    expect(actionsFor()).toEqual({ actions: [] })
  })

  it('finds the action that was clicked, even on its icon', () => {
    const cell = document.createElement('div')
    cell.innerHTML = '<button data-action="edit"><i></i></button>'
    const click = (target: Element) => clickedAction({ event: { target } as unknown as Event } as CellClickedEvent)

    expect(click(cell.querySelector('i'))).toBe('edit')
    expect(click(cell)).toBeNull()
  })
})
