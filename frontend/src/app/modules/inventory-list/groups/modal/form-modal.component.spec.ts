import { TestBed } from '@angular/core/testing'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { of } from 'rxjs'
import { GroupsService, OrganizationService, UserService } from '@seed/api'
import { FormModalComponent } from './form-modal.component'

const campuses = [{ id: 2, name: 'East' }]

describe('FormModalComponent (inventory group)', () => {
  function setup(ali_id: number) {
    TestBed.configureTestingModule({
      providers: [
        { provide: MAT_DIALOG_DATA, useValue: { id: null, group: null, groups: [], mode: 'create', orgId: 1 } },
        { provide: MatDialogRef, useValue: {} },
        { provide: GroupsService, useValue: {} },
        {
          provide: OrganizationService,
          useValue: {
            accessLevelTree$: of({ accessLevelNames: ['Root', 'Campus', 'Building'], accessLevelTree: [] }),
            accessLevelInstancesByDepth$: of({ 0: [{ id: 1, name: 'Root' }], 1: campuses }),
          },
        },
        { provide: UserService, useValue: { currentUser$: of({ ali_id }) } },
      ],
    })
    const component = TestBed.runInInjectionContext(() => new FormModalComponent())
    component.ngOnInit()
    return { component, ...component.form.controls }
  }

  it('suggests the highest access level the user can create groups in', () => {
    const { access_level, access_level_instance } = setup(1)
    expect([access_level.value, access_level_instance.value]).toEqual(['Root', 1])
    expect(access_level_instance.touched).toBe(false)

    TestBed.resetTestingModule()
    const campusUser = setup(2)
    expect([campusUser.access_level.value, campusUser.access_level_instance.value]).toEqual(['Campus', 2])
  })

  it('recovers from an access level without instances', () => {
    const { component, access_level, access_level_instance } = setup(1)

    // The missing instance is shown as an error without touching its field
    access_level.setValue('Building')
    expect(component.accessLevelInstances).toEqual([])
    expect(access_level_instance.invalid && access_level_instance.touched).toBe(true)

    access_level.setValue('Campus')
    expect(component.accessLevelInstances).toEqual(campuses)
    expect(access_level_instance.value).toBe(2)
  })
})
