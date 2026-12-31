import { TestBed } from '@angular/core/testing'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { TranslocoService } from '@jsverse/transloco'
import { of } from 'rxjs'
import { OrganizationService, UserService } from '@seed/api'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { FormModalComponent } from './form-modal.component'

describe('FormModalComponent (organization member)', () => {
  function setup(organizationService: Partial<OrganizationService> = {}) {
    TestBed.configureTestingModule({
      providers: [
        { provide: MAT_DIALOG_DATA, useValue: { member: null, orgId: 1 } },
        { provide: MatDialogRef, useValue: {} },
        { provide: OrganizationService, useValue: organizationService },
        { provide: SnackBarService, useValue: {} },
        { provide: TranslocoService, useValue: { translate: (key: string) => key } },
        { provide: UserService, useValue: {} },
      ],
    })
    return TestBed.runInInjectionContext(() => new FormModalComponent())
  }

  it('limits first and last names to the 30 characters the server stores', () => {
    const { form } = setup()

    for (const name of ['first_name', 'last_name'] as const) {
      form.controls[name].setValue('x'.repeat(30))
      expect(form.controls[name].valid).toBe(true)
      form.controls[name].setValue('x'.repeat(31))
      expect(form.controls[name].valid).toBe(false)
    }
  })

  it('suggests the highest access level and recovers from one without instances', () => {
    const campuses = [{ id: 2, name: 'East' }]
    const component = setup({
      accessLevelTree$: of({ accessLevelNames: ['Root', 'Campus', 'Building'], accessLevelTree: [] }),
      accessLevelInstancesByDepth$: of({ 0: [{ id: 1, name: 'Root' }], 1: campuses }),
    })
    component.ngOnInit()
    const { access_level, access_level_instance_id } = component.form.controls

    // The highest level is suggested
    expect(access_level.value).toBe('Root')
    expect(access_level_instance_id.value).toBe(1)
    expect(access_level_instance_id.touched).toBe(false)

    // A missing instance is shown as an error without touching its field
    access_level.setValue('Building')
    expect(component.accessLevelInstances).toEqual([])
    expect(access_level_instance_id.invalid && access_level_instance_id.touched).toBe(true)

    access_level.setValue('Campus')
    expect(component.accessLevelInstances).toEqual(campuses)
    expect(access_level_instance_id.value).toBe(2)
  })
})
