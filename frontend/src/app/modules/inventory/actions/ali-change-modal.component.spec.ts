import { TestBed } from '@angular/core/testing'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { provideNoopAnimations } from '@angular/platform-browser/animations'
import type { Observable } from 'rxjs'
import { EMPTY, of, throwError } from 'rxjs'
import type { Mock } from 'vitest'
import type { AccessLevelsByDepth, AccessLevelTree } from '@seed/api'
import { InventoryService, OrganizationService } from '@seed/api'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { AliChangeModalComponent } from './ali-change-modal.component'

const TRANSLATIONS = { 'Move Properties': 'Move Properties', 'Move Property': 'Move Property' }

const tree = { accessLevelNames: ['Root', 'Campus', 'Building'], accessLevelTree: [] } as AccessLevelTree
const byDepth: AccessLevelsByDepth = {
  0: [{ id: 1, name: 'Root' }],
  1: [
    { id: 2, name: 'East' },
    { id: 3, name: 'West' },
  ],
  2: [
    { id: 4, name: 'A' },
    { id: 5, name: 'B' },
  ],
}

describe('AliChangeModalComponent', () => {
  let filterAccessLevelsByViews: Mock
  let movePropertiesToAccessLevelInstance: Mock

  function setup(currentAliIds: number[] | Observable<number[]>, viewIds = [10, 11]) {
    const currentAliIds$ = Array.isArray(currentAliIds) ? of(currentAliIds) : currentAliIds
    filterAccessLevelsByViews = vi.fn().mockName('filterAccessLevelsByViews').mockReturnValue(currentAliIds$)
    movePropertiesToAccessLevelInstance = vi.fn().mockName('movePropertiesToAccessLevelInstance').mockReturnValue(of({}))
    TestBed.configureTestingModule({
      imports: [AliChangeModalComponent, MatIconTestingModule, getTranslocoTestingModule(TRANSLATIONS)],
      providers: [
        // eslint-disable-next-line @typescript-eslint/no-deprecated -- Material still animates with @angular/animations triggers
        provideNoopAnimations(),
        { provide: MAT_DIALOG_DATA, useValue: { orgId: 7, viewIds } },
        { provide: MatDialogRef, useValue: { afterOpened: () => EMPTY, close: vi.fn() } },
        { provide: InventoryService, useValue: { movePropertiesToAccessLevelInstance } },
        {
          provide: OrganizationService,
          useValue: { accessLevelTree$: of(tree), accessLevelInstancesByDepth$: of(byDepth), filterAccessLevelsByViews },
        },
      ],
    })
    const fixture = TestBed.createComponent(AliChangeModalComponent)
    fixture.detectChanges()
    const component = fixture.componentInstance
    const submit = () => (fixture.nativeElement as HTMLElement).querySelectorAll<HTMLButtonElement>('mat-dialog-actions button')[1]
    return { fixture, component, submit }
  }

  it('preselects the shared current instance and disables the move until another is chosen', () => {
    const { fixture, component, submit } = setup([4])

    expect(filterAccessLevelsByViews).toHaveBeenCalledExactlyOnceWith(7, 'properties', [10, 11])
    expect(component.form.value).toEqual({ access_level: 'Building', access_level_instance: 4 })
    expect(component.accessLevelInstances).toEqual(byDepth[2])
    expect(submit().disabled).toBe(true)

    component.form.controls.access_level_instance.setValue(5)
    fixture.detectChanges()

    expect(submit().disabled).toBe(false)
  })

  it('leaves the fields empty when the properties are in different instances', () => {
    const { fixture, component, submit } = setup([4, 3])

    expect(component.form.value).toEqual({ access_level: null, access_level_instance: null })

    component.form.controls.access_level.setValue('Building')
    component.form.controls.access_level_instance.setValue(4)
    fixture.detectChanges()

    expect(submit().disabled).toBe(false)
  })

  it('still offers every instance when the current ones cannot be fetched', () => {
    const { component } = setup(throwError(() => new Error('500')))

    expect(component.accessLevelNames).toEqual(tree.accessLevelNames)
    component.form.controls.access_level.setValue('Campus')

    expect(component.accessLevelInstances).toEqual(byDepth[1])
  })

  it('clears the instance when the level changes', () => {
    const { component } = setup([4])

    component.form.controls.access_level.setValue('Campus')

    expect(component.form.value.access_level_instance).toBeNull()
    expect(component.accessLevelInstances).toEqual(byDepth[1])
  })

  it('labels the move by the number of properties', () => {
    expect(setup([4], [10]).submit().textContent.trim()).toBe('Move Property')
    TestBed.resetTestingModule()
    expect(setup([4]).submit().textContent.trim()).toBe('Move Properties')
  })

  it('moves the properties to the chosen instance', () => {
    const { component } = setup([4])
    component.form.controls.access_level_instance.setValue(5)

    component.onSubmit()

    expect(movePropertiesToAccessLevelInstance).toHaveBeenCalledExactlyOnceWith(7, 5, [10, 11])
  })
})
