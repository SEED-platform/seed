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
    const columnService = jasmine.createSpyObj<ColumnService>('ColumnService', ['updateMultipleColumns', 'getPropertyColumns'])
    columnService.updateMultipleColumns.and.returnValue(of({ progress_key: 'key' }) as never)
    const refresh$ = new Subject<Column[]>()
    columnService.getPropertyColumns.and.returnValue(refresh$)
    const progress$ = new Subject<{ status: string }>()
    const uploaderService = jasmine.createSpyObj<UploaderService>('UploaderService', ['checkProgressLoop'])
    uploaderService.checkProgressLoop.and.returnValue(progress$ as never)
    TestBed.configureTestingModule({
      providers: [
        { provide: ColumnService, useValue: columnService },
        { provide: UploaderService, useValue: uploaderService },
        { provide: Router, useValue: {} },
        { provide: SnackBarService, useValue: jasmine.createSpyObj<SnackBarService>('SnackBarService', ['success', 'alert']) },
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
    expect(component.isSaving).toBeTrue()
    expect(component.addExcludeForm.disabled).toBeTrue()
    expect(component.addEmptyForm.disabled).toBeTrue()
    expect(component.addMergeProtectedForm.disabled).toBeTrue()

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
      expect(component.dirty).toBeFalse()
      expect(columnService.updateMultipleColumns).toHaveBeenCalledTimes(1)
    }
    attemptEdits()
    completeTask()
    expect(component.isSaving).toBeTrue()
    attemptEdits()
    refresh$.next([column])
    refresh$.complete()

    expect(component.isSaving).toBeFalse()
    expect(component.addExcludeForm.enabled).toBeTrue()
    expect(component.addEmptyForm.enabled).toBeTrue()
    expect(component.addMergeProtectedForm.enabled).toBeTrue()
    component.removeExcluded(column)
    expect(component.dirty).toBeTrue()
  })

  it('stays clean and unlocks editing when the successful save cannot refresh', () => {
    const { component, columnService, completeTask } = setup()
    columnService.getPropertyColumns.and.returnValue(throwError(() => new Error('Refresh failed')))
    component.save()
    completeTask()
    expect(component.dirty).toBeFalse()
    expect(component.isSaving).toBeFalse()
    expect(component.addExcludeForm.enabled).toBeTrue()
    component.ngOnDestroy()
    expect(columnService.updateMultipleColumns).toHaveBeenCalledTimes(1)
  })

  it('unlocks editing and keeps changes for retry when the save fails', () => {
    const { component, columnService } = setup()
    columnService.updateMultipleColumns.and.returnValue(throwError(() => new Error('Update failed')))
    component.save()
    expect(component.dirty).toBeTrue()
    expect(component.isSaving).toBeFalse()
    expect(component.addExcludeForm.enabled).toBeTrue()
    expect(component.addEmptyForm.enabled).toBeTrue()
    expect(component.addMergeProtectedForm.enabled).toBeTrue()
  })
})
