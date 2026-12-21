import { TestBed } from '@angular/core/testing'
import { Router } from '@angular/router'
import { TranslocoService } from '@jsverse/transloco'
import { of, Subject, throwError } from 'rxjs'
import type { Column } from '@seed/api'
import { ColumnService } from '@seed/api'
import { UploaderService } from '@seed/services/uploader/uploader.service'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { ImportSettingsComponent } from './import-settings.component'

describe('ImportSettingsComponent saving', () => {
  const setup = () => {
    const columnService = {
      updateMultipleColumns: vi.fn().mockName('ColumnService.updateMultipleColumns'),
      getPropertyColumns: vi.fn().mockName('ColumnService.getPropertyColumns'),
    }
    columnService.updateMultipleColumns.mockReturnValue(of({ progress_key: 'key' }))
    const refresh$ = new Subject<Column[]>()
    columnService.getPropertyColumns.mockReturnValue(refresh$)
    const progress$ = new Subject<{ status: string }>()
    const uploaderService = {
      checkProgressLoop: vi.fn().mockName('UploaderService.checkProgressLoop'),
    }
    uploaderService.checkProgressLoop.mockReturnValue(progress$)
    TestBed.configureTestingModule({
      providers: [
        { provide: ColumnService, useValue: columnService },
        { provide: UploaderService, useValue: uploaderService },
        { provide: Router, useValue: {} },
        {
          provide: SnackBarService,
          useValue: {
            success: vi.fn().mockName('SnackBarService.success'),
            alert: vi.fn().mockName('SnackBarService.alert'),
          },
        },
        { provide: TranslocoService, useValue: { translate: (key: string) => key } },
      ],
    })
    const component = TestBed.runInInjectionContext(() => new ImportSettingsComponent())
    const column = {
      id: 1,
      organization_id: 1,
      display_name: 'Address',
      is_excluded_from_hash: false,
      recognize_empty: false,
      merge_protection: 'Favor New',
    } as Column
    component.type = 'PropertyState'
    component.prepareColumns([column])
    component.addExcludeForm.setValue({ column: column.id })
    component.addExcluded()

    const completeTask = () => {
      progress$.next({ status: 'success' })
      progress$.complete()
    }
    return { component, column, columnService, refresh$, completeTask }
  }

  it('blocks all edits and duplicate saves until the task and reload finish', () => {
    const { component, column, columnService, refresh$, completeTask } = setup()
    component.save()
    expect(component.isSaving).toBe(true)
    expect(component.addExcludeForm.disabled).toBe(true)
    expect(component.addEmptyForm.disabled).toBe(true)
    expect(component.addMergeProtectedForm.disabled).toBe(true)

    const attemptEdits = () => {
      component.addExcluded()
      component.addEmpty()
      component.addMerge()
      component.removeExcluded(column)
      component.removeEmpty(column)
      component.removeMergeProtected(column)
      component.save()
      expect(component.excludedColumns).toEqual([column])
      expect(component.emptyColumns).toEqual([])
      expect(component.mergeProtectedColumns).toEqual([])
      expect(component.removedExcludedColumns).toEqual([])
      expect(component.removedEmptyColumns).toEqual([])
      expect(component.removedMergeProtectedColumns).toEqual([])
      expect(component.dirty).toBe(false)
      expect(columnService.updateMultipleColumns).toHaveBeenCalledTimes(1)
    }
    attemptEdits()
    completeTask()
    expect(component.isSaving).toBe(true)
    attemptEdits()
    refresh$.next([column])
    refresh$.complete()

    expect(component.isSaving).toBe(false)
    expect(component.addExcludeForm.enabled).toBe(true)
    expect(component.addEmptyForm.enabled).toBe(true)
    expect(component.addMergeProtectedForm.enabled).toBe(true)
    component.removeExcluded(column)
    expect(component.dirty).toBe(true)
  })

  it('stays clean and unlocks editing when the successful save cannot refresh', () => {
    const { component, columnService, completeTask } = setup()
    columnService.getPropertyColumns.mockReturnValue(throwError(() => new Error('Refresh failed')))
    component.save()
    completeTask()
    expect(component.dirty).toBe(false)
    expect(component.isSaving).toBe(false)
    expect(component.addExcludeForm.enabled).toBe(true)
    component.ngOnDestroy()
    expect(columnService.updateMultipleColumns).toHaveBeenCalledTimes(1)
  })

  it('unlocks editing and keeps changes for retry when the save fails', () => {
    const { component, columnService } = setup()
    columnService.updateMultipleColumns.mockReturnValue(throwError(() => new Error('Update failed')))
    component.save()
    expect(component.dirty).toBe(true)
    expect(component.isSaving).toBe(false)
    expect(component.addExcludeForm.enabled).toBe(true)
    expect(component.addEmptyForm.enabled).toBe(true)
    expect(component.addMergeProtectedForm.enabled).toBe(true)
  })
})
