import { TestBed } from '@angular/core/testing'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { TranslocoService } from '@jsverse/transloco'
import { OrganizationService, UserService } from '@seed/api'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { FormModalComponent } from './form-modal.component'

describe('FormModalComponent (organization member)', () => {
  it('limits first and last names to the 30 characters the server stores', () => {
    TestBed.configureTestingModule({
      providers: [
        { provide: MAT_DIALOG_DATA, useValue: { member: null, orgId: 1 } },
        { provide: MatDialogRef, useValue: {} },
        { provide: OrganizationService, useValue: {} },
        { provide: SnackBarService, useValue: {} },
        { provide: TranslocoService, useValue: { translate: (key: string) => key } },
        { provide: UserService, useValue: {} },
      ],
    })
    const { form } = TestBed.runInInjectionContext(() => new FormModalComponent())

    for (const name of ['first_name', 'last_name'] as const) {
      form.controls[name].setValue('x'.repeat(30))
      expect(form.controls[name].valid).toBe(true)
      form.controls[name].setValue('x'.repeat(31))
      expect(form.controls[name].valid).toBe(false)
    }
  })
})
