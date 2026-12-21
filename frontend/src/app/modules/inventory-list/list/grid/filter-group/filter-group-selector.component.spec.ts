import { TestBed } from '@angular/core/testing'
import { MatDialog } from '@angular/material/dialog'
import { NEVER } from 'rxjs'
import type { FilterGroup } from '@seed/api'
import { FilterGroupService } from '@seed/api'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { FilterGroupSelectorComponent } from './filter-group-selector.component'

describe('FilterGroupSelectorComponent', () => {
  it('resets its filter group and labels without applying that', () => {
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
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
