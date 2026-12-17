import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { of, throwError } from 'rxjs'
import type { MockedObject } from 'vitest'
import type { BriefOrganization, CurrentUser } from '@seed/api'
import { OrganizationService, UserService } from '@seed/api'
import { ConfirmationService } from '@seed/services'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { OrganizationSelectorComponent } from './organization-selector.component'

// Superusers see every organization but can only use the ones they are a member of, so picking another one offers to
// add them as an owner instead of refusing to switch (SEED issue #4618)
describe('OrganizationSelectorComponent', () => {
  let component: OrganizationSelectorComponent
  let fixture: ComponentFixture<OrganizationSelectorComponent>
  let organizationService: MockedObject<OrganizationService>
  let userService: MockedObject<UserService>
  let confirmationService: MockedObject<ConfirmationService>
  let snackBar: MockedObject<SnackBarService>

  const memberOrg = { id: 1, name: 'Member Org', user_role: 'owner' } as BriefOrganization
  const otherOrg = { id: 2, name: 'Other <Org>', user_role: null } as BriefOrganization

  const setup = async (currentUser: Partial<CurrentUser>, dialogResult = 'confirmed') => {
    organizationService = {
      addUserToOrganization: vi.fn().mockName('OrganizationService.addUserToOrganization'),
      getBrief: vi.fn().mockName('OrganizationService.getBrief'),
      organizations$: of([memberOrg, otherOrg]),
    } as unknown as MockedObject<OrganizationService>
    organizationService.addUserToOrganization.mockReturnValue(of({ status: 'success' }))
    organizationService.getBrief.mockReturnValue(of([memberOrg, { ...otherOrg, user_role: 'owner' }]))
    userService = {
      setDefaultOrganization: vi.fn().mockName('UserService.setDefaultOrganization'),
      currentUser$: of(currentUser as CurrentUser),
    } as unknown as MockedObject<UserService>
    userService.setDefaultOrganization.mockReturnValue(of({ status: 'success' } as never))
    confirmationService = {
      open: vi.fn().mockName('ConfirmationService.open'),
    } as unknown as MockedObject<ConfirmationService>
    confirmationService.open.mockReturnValue({ afterClosed: () => of(dialogResult) } as never)
    snackBar = {
      alert: vi.fn().mockName('SnackBarService.alert'),
    } as unknown as MockedObject<SnackBarService>

    await TestBed.configureTestingModule({
      imports: [OrganizationSelectorComponent, MatIconTestingModule, getTranslocoTestingModule()],
      providers: [
        { provide: OrganizationService, useValue: organizationService },
        { provide: UserService, useValue: userService },
        { provide: ConfirmationService, useValue: confirmationService },
        { provide: SnackBarService, useValue: snackBar },
      ],
    }).compileComponents()

    fixture = TestBed.createComponent(OrganizationSelectorComponent)
    component = fixture.componentInstance
    fixture.detectChanges()
  }

  it('names the current organization, or invites superusers without one to join one', async () => {
    const label = () => (fixture.nativeElement as HTMLElement).querySelector('button').textContent.replace(/\s+/g, ' ').trim()

    await setup({ id: 3, org_id: 1, org_name: 'Member Org', ali_name: 'root' })
    expect(label()).toContain('Member Org|root')

    TestBed.resetTestingModule()
    await setup({ id: 3, is_superuser: true, org_name: '', ali_name: '' })
    expect(label()).toBe('Join Organization')
  })

  it('switches to an organization the user is a member of without asking', async () => {
    await setup({ id: 3, is_superuser: true, org_name: 'Member Org' })

    component.selectOrganization(memberOrg)

    expect(confirmationService.open).not.toHaveBeenCalled()
    expect(userService.setDefaultOrganization).toHaveBeenCalledExactlyOnceWith(1)
  })

  it('offers to add a superuser to an organization they are not a member of, then switches to it', async () => {
    await setup({ id: 3, is_superuser: true, org_name: 'Member Org' })

    component.selectOrganization(otherOrg)

    expect(confirmationService.open).toHaveBeenCalledTimes(1)
    const { message } = vi.mocked(confirmationService.open).mock.lastCall[0]
    expect(message).toContain('<strong>Other &lt;Org&gt;</strong>')
    expect(organizationService.addUserToOrganization).toHaveBeenCalledExactlyOnceWith(2, 3)
    expect(organizationService.getBrief).toHaveBeenCalled()
    expect(userService.setDefaultOrganization).toHaveBeenCalledExactlyOnceWith(2)
  })

  it('stays on the current organization when the superuser declines', async () => {
    await setup({ id: 3, is_superuser: true, org_name: 'Member Org' }, 'canceled')

    component.selectOrganization(otherOrg)

    expect(organizationService.addUserToOrganization).not.toHaveBeenCalled()
    expect(userService.setDefaultOrganization).not.toHaveBeenCalled()
  })

  it('does not switch when adding the superuser fails', async () => {
    await setup({ id: 3, is_superuser: true, org_name: 'Member Org' })
    organizationService.addUserToOrganization.mockReturnValue(throwError(() => new Error('Forbidden')))

    component.selectOrganization(otherOrg)

    expect(userService.setDefaultOrganization).not.toHaveBeenCalled()
  })

  it('still refuses a non-superuser who somehow sees an organization they are not a member of', async () => {
    await setup({ id: 4, is_superuser: false, org_name: 'Member Org' })

    component.selectOrganization(otherOrg)

    expect(confirmationService.open).not.toHaveBeenCalled()
    expect(snackBar.alert).toHaveBeenCalled()
    expect(userService.setDefaultOrganization).not.toHaveBeenCalled()
  })
})
