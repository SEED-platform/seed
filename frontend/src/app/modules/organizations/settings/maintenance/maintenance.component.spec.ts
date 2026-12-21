import { NO_ERRORS_SCHEMA } from '@angular/core'
import { TestBed } from '@angular/core/testing'
import type { MatDialogRef } from '@angular/material/dialog'
import { MatDialog } from '@angular/material/dialog'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { provideRouter, Router } from '@angular/router'
import { of } from 'rxjs'
import type { UserAuth } from '@seed/api'
import { OrganizationService, UserService } from '@seed/api'
import { AlertComponent } from '@seed/components'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { MaintenanceComponent } from './maintenance.component'
import { DeleteOrganizationModalComponent } from './modal/delete-organization-modal.component'

describe('MaintenanceComponent', () => {
  const organization = { id: 7, name: 'My Org' }
  const refreshAfterDeletion = vi.fn().mockName('refreshAfterDeletion')

  const createComponent = (auth: UserAuth, dialogResult = false, org_id: number | string = organization.id) => {
    vi.clearAllMocks()
    refreshAfterDeletion.mockReturnValue(of({}))
    TestBed.configureTestingModule({
      imports: [MaintenanceComponent, MatIconTestingModule, getTranslocoTestingModule()],
      providers: [
        provideRouter([]),
        { provide: OrganizationService, useValue: { currentOrganization$: of(organization), refreshAfterDeletion } },
        { provide: UserService, useValue: { auth$: of(auth), currentUser$: of({ org_id }) } },
      ],
    })
    // The alert needs an animations provider
    TestBed.overrideComponent(MaintenanceComponent, { remove: { imports: [AlertComponent] }, add: { schemas: [NO_ERRORS_SCHEMA] } })
    const navigateByUrl = vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true)
    const fixture = TestBed.createComponent(MaintenanceComponent)
    // MaterialImports provides MatDialog to the component, so spy on its instance
    const open = vi
      .spyOn(fixture.debugElement.injector.get(MatDialog), 'open')
      .mockReturnValue({ afterClosed: () => of(dialogResult) } as MatDialogRef<unknown>)
    fixture.detectChanges()
    const element = fixture.nativeElement as HTMLElement
    const deleteButton = element.querySelector<HTMLButtonElement>('button[color=warn]')
    return { deleteButton, element, navigateByUrl, open }
  }

  it('only offers the actions to owners', () => {
    const { deleteButton, element } = createComponent({ requires_owner: false })
    expect(deleteButton).toBeNull()
    expect(element.textContent).toContain('You must be an organization owner to perform maintenance actions.')
  })

  it("doesn't offer to delete an organization that is not the user's current one", () => {
    // e.g., that of another account that was signed in before
    for (const org_id of [8, '']) {
      expect(createComponent({ requires_owner: true }, false, org_id).deleteButton).toBeNull()
      TestBed.resetTestingModule()
    }
  })

  it('leaves the page before switching to another organization', async () => {
    const { deleteButton, navigateByUrl, open } = createComponent({ requires_owner: true }, true)

    deleteButton.click()
    expect(open).toHaveBeenCalledExactlyOnceWith(DeleteOrganizationModalComponent, expect.objectContaining({ data: { organization } }))
    expect(navigateByUrl).toHaveBeenCalledExactlyOnceWith('/dashboard')
    await vi.waitFor(() => {
      expect(refreshAfterDeletion).toHaveBeenCalledTimes(1)
    })
    expect(navigateByUrl).toHaveBeenCalledBefore(refreshAfterDeletion)
  })

  it('stays on the page when the dialog is canceled', () => {
    const { deleteButton, navigateByUrl } = createComponent({ requires_owner: true })

    deleteButton.click()
    expect(refreshAfterDeletion).not.toHaveBeenCalled()
    expect(navigateByUrl).not.toHaveBeenCalled()
  })
})
