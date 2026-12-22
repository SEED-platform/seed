import { ElementRef } from '@angular/core'
import { TestBed } from '@angular/core/testing'
import { MatDialog } from '@angular/material/dialog'
import { NEVER } from 'rxjs'
import type { FilterGroup } from '@seed/api'
import { FilterGroupService } from '@seed/api'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { FilterGroupSelectorComponent } from './filter-group-selector.component'

describe('FilterGroupSelectorComponent', () => {
  it('fills the label toggle icon in the primary color once labels are selected', () => {
    TestBed.configureTestingModule({
      imports: [FilterGroupSelectorComponent, getTranslocoTestingModule()],
      providers: [
        { provide: FilterGroupService, useValue: { filterGroups$: NEVER } },
        { provide: MatDialog, useValue: {} },
        { provide: SnackBarService, useValue: {} },
      ],
    })
    const fixture = TestBed.createComponent(FilterGroupSelectorComponent)
    fixture.detectChanges()
    const icon = (fixture.nativeElement as HTMLElement).querySelector('button[aria-expanded] mat-icon')
    expect([icon.getAttribute('fontIcon'), icon.classList.contains('text-primary!')]).toEqual(['label_outline', false])

    fixture.componentInstance.toggleLabel(5, 'or')
    fixture.detectChanges()
    expect([icon.getAttribute('fontIcon'), icon.classList.contains('text-primary!')]).toEqual(['label', true])
  })

  it('closes the label panel on a click outside it, but not on one inside', () => {
    TestBed.configureTestingModule({
      imports: [FilterGroupSelectorComponent, getTranslocoTestingModule()],
      providers: [
        { provide: FilterGroupService, useValue: { filterGroups$: NEVER } },
        { provide: MatDialog, useValue: {} },
        { provide: SnackBarService, useValue: {} },
      ],
    })
    const fixture = TestBed.createComponent(FilterGroupSelectorComponent)
    fixture.detectChanges()
    const component = fixture.componentInstance
    const host = fixture.nativeElement as HTMLElement

    // A click inside the component, here on the Filter Group field, reaches the document but leaves the panel open
    component.showLabelPanel = true
    host.querySelector('mat-form-field').dispatchEvent(new MouseEvent('click', { bubbles: true }))
    expect(component.showLabelPanel).toBe(true)

    document.body.click()
    expect(component.showLabelPanel).toBe(false)
  })

  it('resets its filter group and labels without applying that', () => {
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        // Created with new, so the component's host element is provided
        { provide: ElementRef, useValue: new ElementRef(document.createElement('div')) },
        { provide: FilterGroupService, useValue: { filterGroups$: NEVER } },
        { provide: MatDialog, useValue: {} },
        { provide: SnackBarService, useValue: {} },
      ],
    })
    const component = TestBed.runInInjectionContext(() => new FilterGroupSelectorComponent())
    component.filterGroups = [{ id: 1, name: 'Saved', and_labels: [5] } as FilterGroup]
    component.onFilterGroupChange(1)
    component.toggleLabel(6, 'exclude')
    expect([component.selectedFilterGroup.id, component.modified, component.hasLabelSelections]).toEqual([1, true, true])

    const emitted = vi.fn()
    component.filterGroupApplied.subscribe(emitted)
    component.labelSelectionsChanged.subscribe(emitted)
    component.reset()

    expect([component.selectedFilterGroupId, component.selectedFilterGroup]).toEqual([null, null])
    expect([component.modified, component.hasLabelSelections]).toEqual([false, false])
    expect(emitted).not.toHaveBeenCalled()
  })
})
