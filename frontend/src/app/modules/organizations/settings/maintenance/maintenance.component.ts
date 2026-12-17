import { AsyncPipe } from '@angular/common'
import { ChangeDetectionStrategy, Component, inject } from '@angular/core'
import { MatDialog } from '@angular/material/dialog'
import { Router } from '@angular/router'
import { filter, switchMap } from 'rxjs'
import type { Organization } from '@seed/api'
import { OrganizationService, UserService } from '@seed/api'
import { AlertComponent, PageComponent, TableContainerComponent } from '@seed/components'
import { SharedImports } from '@seed/directives'
import { MaterialImports } from '@seed/materials'
import { DeleteOrganizationModalComponent } from './modal/delete-organization-modal.component'

@Component({
  selector: 'seed-organizations-settings-maintenance',
  templateUrl: './maintenance.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [AlertComponent, AsyncPipe, MaterialImports, PageComponent, SharedImports, TableContainerComponent],
})
export class MaintenanceComponent {
  private _dialog = inject(MatDialog)
  private _organizationService = inject(OrganizationService)
  private _router = inject(Router)
  private _userService = inject(UserService)
  auth$ = this._userService.auth$
  organization$ = this._organizationService.currentOrganization$

  deleteOrganization(organization: Organization) {
    this._dialog
      .open(DeleteOrganizationModalComponent, {
        width: '40rem',
        disableClose: true,
        // Stay open when going back in the browser, since the deletion continues and the steps below still have to run
        closeOnNavigation: false,
        data: { organization },
      })
      .afterClosed()
      .pipe(
        filter(Boolean),
        switchMap(() => this._router.navigateByUrl('/dashboard')),
        switchMap(() => this._organizationService.refreshAfterDeletion()),
      )
      .subscribe({ error: () => undefined })
  }
}
