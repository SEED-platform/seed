import { TestBed } from '@angular/core/testing'
import { MatDialog } from '@angular/material/dialog'
import { of, Subject, throwError } from 'rxjs'
import type { AccessLevelTree, AdminOrganization, ProgressResponse, ProgressStatus } from '@seed/api'
import { OrganizationService, ProgressService, UserService } from '@seed/api'
import { ConfirmationService } from '@seed/services'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { AdminComponent } from './admin.component'

describe('AdminComponent deletions', () => {
  const org = { id: 7, name: 'My <Org>' } as AdminOrganization

  const setup = (confirmed = true) => {
    const progress$ = new Subject<ProgressResponse>()
    const organizationService = {
      deleteOrganization: vi.fn(() => of({ progress_key: 'key' })),
      deleteOrganizationInventory: vi.fn(() => of({ progress_key: 'key' })),
      getAllOrganizations: vi.fn(() => of([])),
      refreshAfterDeletion: vi.fn(() => of({})),
    }
    const openConfirmation = vi.fn(() => ({ afterClosed: () => of(confirmed ? 'confirmed' : 'canceled') }))
    const snackBar = { alert: vi.fn().mockName('alert'), success: vi.fn().mockName('success') }
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        { provide: ConfirmationService, useValue: { open: openConfirmation } },
        { provide: MatDialog, useValue: { open: () => ({ afterClosed: () => of(confirmed) }) } },
        { provide: OrganizationService, useValue: organizationService },
        { provide: ProgressService, useValue: { checkProgressLoop$: () => progress$ } },
        { provide: SnackBarService, useValue: snackBar },
        { provide: UserService, useValue: {} },
      ],
    })
    const component = TestBed.runInInjectionContext(() => new AdminComponent())
    const respond = (status: ProgressStatus, progress: number) => {
      progress$.next({ status, progress } as ProgressResponse)
    }
    const finish = (status: ProgressStatus) => {
      respond(status, 100)
      progress$.complete()
    }
    return { component, finish, openConfirmation, organizationService, respond, snackBar }
  }

  for (const method of ['deleteOrganization', 'removeInventory'] as const) {
    describe(method, () => {
      it('shows the progress and only reports success once the task is done', () => {
        const { component, finish, organizationService, respond, snackBar } = setup()
        component[method](org)
        expect(component.deletions.get(org.id)).toBe(0)

        respond('running', 100)
        expect(component.deletions.get(org.id)).toBe(100)
        expect(snackBar.success).not.toHaveBeenCalled()

        finish('success')
        expect(component.deletions.has(org.id)).toBe(false)
        expect(snackBar.success).toHaveBeenCalledTimes(1)
        expect(snackBar.alert).not.toHaveBeenCalled()
        expect(organizationService.getAllOrganizations).toHaveBeenCalledTimes(1)
        expect(organizationService.refreshAfterDeletion).toHaveBeenCalledTimes(method === 'deleteOrganization' ? 1 : 0)
      })

      it('reports a failed task', () => {
        const { component, finish, organizationService, snackBar } = setup()
        component[method](org)
        finish('error')

        expect(component.deletions.has(org.id)).toBe(false)
        expect(snackBar.alert).toHaveBeenCalledTimes(1)
        expect(snackBar.success).not.toHaveBeenCalled()
        expect(organizationService.refreshAfterDeletion).not.toHaveBeenCalled()
      })
    })
  }

  it('asks first, and does nothing if canceled', () => {
    const { component, openConfirmation, organizationService } = setup(false)
    component.removeInventory(org)
    component.deleteOrganization(org)

    // The organization's name is shown as text, since the message is HTML
    expect(openConfirmation).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({ message: expect.stringContaining('<strong>My &lt;Org&gt;</strong>') as string }),
    )
    expect(organizationService.deleteOrganizationInventory).not.toHaveBeenCalled()
    expect(organizationService.deleteOrganization).not.toHaveBeenCalled()
    expect(component.deletions.size).toBe(0)
  })

  it('ignores the buttons, which stay focusable, while a deletion is running', () => {
    const { component, openConfirmation, organizationService } = setup()
    component.deleteOrganization(org)
    component.deleteOrganization(org)
    component.removeInventory(org)
    expect(organizationService.deleteOrganization).toHaveBeenCalledTimes(1)
    expect(openConfirmation).not.toHaveBeenCalled()
  })

  it('offers the actions again if the deletion cannot start', () => {
    const { component, organizationService, snackBar } = setup()
    organizationService.deleteOrganization.mockReturnValue(throwError(() => new Error('403')))
    component.deleteOrganization(org)

    expect(component.deletions.has(org.id)).toBe(false)
    expect(snackBar.success).not.toHaveBeenCalled()
  })
})

describe('AdminComponent create user form', () => {
  function setup(organizationService: Partial<OrganizationService> = {}) {
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        { provide: ConfirmationService, useValue: {} },
        { provide: MatDialog, useValue: {} },
        { provide: OrganizationService, useValue: organizationService },
        { provide: ProgressService, useValue: {} },
        { provide: SnackBarService, useValue: {} },
        { provide: UserService, useValue: {} },
      ],
    })
    return TestBed.runInInjectionContext(() => new AdminComponent())
  }

  it('limits first and last names to the 30 characters the server stores', () => {
    const { createUserForm } = setup()

    for (const name of ['firstName', 'lastName'] as const) {
      createUserForm.controls[name].setValue('x'.repeat(30))
      expect(createUserForm.controls[name].valid).toBe(true)
      createUserForm.controls[name].setValue('x'.repeat(31))
      expect(createUserForm.controls[name].valid).toBe(false)
    }
  })

  it('suggests the highest access level and keeps no instance from another level', () => {
    const accessLevelTree = [{ id: 1, name: 'Root', children: [{ id: 2, name: 'East' }] }] as AccessLevelTree['accessLevelTree']
    const component = setup({
      getAccessLevelTree: () => of({ accessLevelNames: ['Root', 'Campus', 'Building'], accessLevelTree }),
    })
    const { accessLevel, accessLevelInstanceId, organizationId } = component.createUserForm.controls

    organizationId.setValue(1)
    component.onCreateUserOrgChange()
    expect([accessLevel.value, accessLevelInstanceId.value]).toEqual(['Root', 1])
    expect(accessLevelInstanceId.touched).toBe(false)

    accessLevel.setValue('Building')
    component.onCreateUserAccessLevelChange()
    expect(accessLevelInstanceId.value).toBeNull()
    expect(accessLevelInstanceId.invalid && accessLevelInstanceId.touched).toBe(true)

    accessLevel.setValue('Campus')
    component.onCreateUserAccessLevelChange()
    expect(accessLevelInstanceId.value).toBe(2)
  })
})
