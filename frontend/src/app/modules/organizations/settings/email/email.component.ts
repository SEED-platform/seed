import type { OnDestroy, OnInit } from '@angular/core'
import { ChangeDetectionStrategy, Component, inject } from '@angular/core'
import { FormControl, FormGroup, ReactiveFormsModule, Validators } from '@angular/forms'
import { TranslocoService } from '@jsverse/transloco'
import { Subject, takeUntil } from 'rxjs'
import type { Organization } from '@seed/api'
import { OrganizationService } from '@seed/api'
import { PageComponent, TableContainerComponent } from '@seed/components'
import { SharedImports } from '@seed/directives'
import { MaterialImports } from '@seed/materials'

@Component({
  selector: 'seed-organizations-settings-email',
  templateUrl: './email.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [MaterialImports, PageComponent, TableContainerComponent, ReactiveFormsModule, SharedImports],
})
export class EmailComponent implements OnDestroy, OnInit {
  private _organizationService = inject(OrganizationService)
  private _translocoService = inject(TranslocoService)
  private readonly _unsubscribeAll$ = new Subject<void>()
  betterVerifiedIcon = ''
  betterVerifiedIconColor = 'primary'
  organization: Organization
  emailForm = new FormGroup({
    new_user_email_from: new FormControl('', [Validators.required, Validators.email]),
    new_user_email_subject: new FormControl('', Validators.required),
    new_user_email_content: new FormControl('', Validators.required),
    new_user_email_signature: new FormControl(''),
  })

  // The text contains literal {{first_name}} / {{sign_up_link}} placeholders that must show with their braces. Read the
  // stored translation directly: translate() would treat them as Transloco params (and passing them back in as params
  // makes Transloco's interpolation loop forever).
  get inviteIntro(): string {
    const key
      = 'Customizes the email sent when a new user is invited to SEED. The body can accept placeholders {{first_name}} and {{sign_up_link}}, including the braces.'
    const translation = this._translocoService.getTranslation(this._translocoService.getActiveLang())
    return (translation?.[key] as string) ?? key
  }

  ngOnInit(): void {
    this._organizationService.currentOrganization$.pipe(takeUntil(this._unsubscribeAll$)).subscribe((organization) => {
      this.organization = organization
      this.emailForm.get('new_user_email_from').setValue(this.organization.new_user_email_from)
      this.emailForm.get('new_user_email_subject').setValue(this.organization.new_user_email_subject)
      this.emailForm.get('new_user_email_content').setValue(this.organization.new_user_email_content)
      this.emailForm.get('new_user_email_signature').setValue(this.organization.new_user_email_signature)
    })
  }

  ngOnDestroy(): void {
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }

  submit(): void {
    if (this.emailForm.valid) {
      this.organization.new_user_email_from = this.emailForm.get('new_user_email_from').value
      this.organization.new_user_email_subject = this.emailForm.get('new_user_email_subject').value
      this.organization.new_user_email_content = this.emailForm.get('new_user_email_content').value
      this.organization.new_user_email_signature = this.emailForm.get('new_user_email_signature').value
      this._organizationService.updateSettings(this.organization).subscribe()
    }
  }
}
