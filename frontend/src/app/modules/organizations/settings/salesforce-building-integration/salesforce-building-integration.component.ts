import type { OnDestroy, OnInit } from '@angular/core'
import { ChangeDetectionStrategy, Component, inject } from '@angular/core'
import { FormControl, FormGroup, ReactiveFormsModule, Validators } from '@angular/forms'
import { MatDialog } from '@angular/material/dialog'
import { MatTableDataSource } from '@angular/material/table'
import { Subject, takeUntil, tap } from 'rxjs'
import type {
  BbSalesforceConfig,
  Column,
  Label,
  Organization,
  SalesforceConfig,
  SalesforceConfigFieldErrors,
  SalesforceConfigSaveError,
  SalesforceCredentials,
  SalesforceMapping,
} from '@seed/api'
import { BbSalesforceService, ColumnService, LabelService, OrganizationService, SalesforceService } from '@seed/api'
import { AlertComponent, PageComponent, TableContainerComponent } from '@seed/components'
import { SharedImports } from '@seed/directives'
import { MaterialImports } from '@seed/materials'
import { naturalSort } from '@seed/utils'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { DeleteModalComponent, FormModalComponent } from './modal'

// The OAuth 2.0 Client Credentials fields, whose backend errors are shown with each field
const CREDENTIAL_FIELDS = ['my_domain_url', 'consumer_key', 'consumer_secret'] as const
type CredentialField = (typeof CREDENTIAL_FIELDS)[number]

@Component({
  selector: 'seed-organizations-settings-salesforce-building-integration',
  templateUrl: './salesforce-building-integration.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [AlertComponent, MaterialImports, PageComponent, TableContainerComponent, ReactiveFormsModule, SharedImports],
})
export class SalesforceBuildingIntegrationComponent implements OnDestroy, OnInit {
  private _organizationService = inject(OrganizationService)
  private _salesforceService = inject(SalesforceService)
  private _bbSalesforceService = inject(BbSalesforceService)
  private _labelService = inject(LabelService)
  private _columnService = inject(ColumnService)
  private readonly _unsubscribeAll$ = new Subject<void>()
  private _dialog = inject(MatDialog)
  private _snackBar = inject(SnackBarService)
  consumerSecretHidden = true
  bbClientSecretHidden = true
  testConnectionStatus: 'idle' | 'success' | 'error' = 'idle'
  testConnectionMessage = ''
  isLoggedIntoBbSalesforce = false
  labels: Label[]
  columns: Column[]
  organization: Organization
  salesforceConfig: SalesforceConfig
  bbSalesforceConfig: BbSalesforceConfig
  salesforceMappings: SalesforceMapping[]
  salesforceMappingsDataSource = new MatTableDataSource<SalesforceMapping>([])
  salesforceMappingColumns = ['salesforce_fieldname', 'column', 'actions']
  salesforceForm = new FormGroup({
    salesforce_enabled: new FormControl(false),
    salesforceConfig: new FormGroup({
      delete_label_after_sync: new FormControl(false),
      id: new FormControl(null),
      organization_id: new FormControl(null),
      indication_label: new FormControl(null),
      violation_label: new FormControl(null),
      compliance_label: new FormControl(null),
      account_rec_type: new FormControl(''),
      contact_rec_type: new FormControl(''),
      unique_benchmark_id_fieldname: new FormControl(''),
      seed_benchmark_id_column: new FormControl(null),
      my_domain_url: new FormControl(''),
      consumer_key: new FormControl(''),
      // Write-only: never populated from the API. Blank (never null, even after a reset) keeps the stored secret
      consumer_secret: new FormControl('', { nonNullable: true }),
      cycle_fieldname: new FormControl(''),
      status_fieldname: new FormControl(''),
      labels_fieldname: new FormControl(''),
      contact_email_column: new FormControl(null),
      contact_name_column: new FormControl(null),
      account_name_column: new FormControl(null),
      default_contact_account_name: new FormControl(''),
      logging_email: new FormControl('', Validators.email),
      benchmark_contact_fieldname: new FormControl(''),
      data_admin_email_column: new FormControl(null),
      data_admin_name_column: new FormControl(null),
      data_admin_account_name_column: new FormControl(null),
      default_data_admin_account_name: new FormControl(''),
      data_admin_contact_fieldname: new FormControl(null),
      update_at_hour: new FormControl(0, [Validators.min(0), Validators.max(23)]),
      update_at_minute: new FormControl(0, [Validators.min(0), Validators.max(59)]),
    }),
  })
  bbSalesforceForm = new FormGroup({
    bb_salesforce_enabled: new FormControl(false),
    bbSalesforceConfig: new FormGroup({
      salesforce_url: new FormControl(''),
      client_id: new FormControl(''),
      client_secret: new FormControl(''),
    }),
  })

  /** Whether the integration is enabled without complete credentials, e.g., after credentials from earlier versions were removed */
  get needsReconfiguration(): boolean {
    const config = this.salesforceConfig
    if (!this.salesforceForm.controls.salesforce_enabled.value || !config) {
      return false
    }
    return !config.my_domain_url || !config.consumer_key || !config.consumer_secret_configured
  }

  /** The translation key that says whether a consumer secret is stored */
  get consumerSecretStatus(): string {
    return this.salesforceConfig?.consumer_secret_configured ? 'SF_CONSUMER_SECRET_CONFIGURED' : 'SF_CONSUMER_SECRET_NOT_CONFIGURED'
  }

  ngOnInit(): void {
    this._organizationService.currentOrganization$.pipe(takeUntil(this._unsubscribeAll$)).subscribe((organization) => {
      this.organization = organization
      this.salesforceForm.get('salesforce_enabled').setValue(this.organization.salesforce_enabled)
      this._setFormEnabledState(this.organization.salesforce_enabled)
      this.bbSalesforceForm.get('bb_salesforce_enabled').setValue(this.organization.bb_salesforce_enabled)
      this._setBbFormEnabledState(this.organization.bb_salesforce_enabled)
      if (this.organization.bb_salesforce_enabled) {
        this._checkBbLoginStatus()
      }
    })
    this._salesforceService.config$.pipe(takeUntil(this._unsubscribeAll$)).subscribe((config) => {
      this.salesforceConfig = config
      for (const field of Object.keys(config)) {
        const key = `salesforceConfig.${field}`
        // The consumer secret is write-only, so a config never populates it
        if (field !== 'consumer_secret' && this.salesforceForm.get(key)) {
          this.salesforceForm.get(key).patchValue(config[field])
        }
      }
      // A loaded or saved config replaces the form's values, so clear a typed secret too (it's never displayed)
      this.salesforceForm.controls.salesforceConfig.controls.consumer_secret.setValue('')
    })
    // Errors from a rejected save are outdated once the form changes (e.g., reverting a changed consumer key resolves
    // the error that asks for the consumer secret again)
    this.salesforceForm.controls.salesforceConfig.valueChanges.pipe(takeUntil(this._unsubscribeAll$)).subscribe(() => {
      this._clearFieldErrors()
    })
    this._bbSalesforceService.config$.pipe(takeUntil(this._unsubscribeAll$)).subscribe((config) => {
      this.bbSalesforceConfig = config
      for (const field of Object.keys(config ?? {})) {
        const key = `bbSalesforceConfig.${field}`
        if (this.bbSalesforceForm.get(key)) {
          this.bbSalesforceForm.get(key).patchValue(config[field])
        }
      }
    })
    this._salesforceService.mappings$.pipe(takeUntil(this._unsubscribeAll$)).subscribe((mappings) => {
      this.salesforceMappings = mappings
      this.salesforceMappingsDataSource.data = mappings
    })
    this._labelService.labels$.pipe(takeUntil(this._unsubscribeAll$)).subscribe((labels) => {
      this.labels = labels
    })
    this._columnService.propertyColumns$.pipe(takeUntil(this._unsubscribeAll$)).subscribe((columns) => {
      this.columns = columns.sort((a, b) => naturalSort(a.display_name, b.display_name))
    })
  }

  ngOnDestroy(): void {
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }

  trackByFn(_index: number, { id }: SalesforceMapping) {
    return id
  }

  refreshMappings(): void {
    this._salesforceService.getMappings(this.organization.id).subscribe()
  }

  addMapping = () => {
    const newMapping: Omit<SalesforceMapping, 'id' | 'column' | 'salesforce_fieldname'> = {
      organization_id: this.organization.id,
    }
    const dialogRef = this._dialog.open(FormModalComponent, {
      width: '40rem',
      data: { salesforceMapping: newMapping, organization_id: this.organization.id },
    })

    dialogRef
      .afterClosed()
      .pipe(
        takeUntil(this._unsubscribeAll$),
        tap(() => {
          this.refreshMappings()
        }),
      )
      .subscribe()
  }

  deleteMapping(sfm: SalesforceMapping) {
    const dialogRef = this._dialog.open(DeleteModalComponent, {
      width: '40rem',
      data: { salesforceMapping: sfm, columnName: this.columns.find((c) => c.id === sfm.column).display_name },
    })

    dialogRef
      .afterClosed()
      .pipe(
        takeUntil(this._unsubscribeAll$),
        tap(() => {
          this.refreshMappings()
        }),
      )
      .subscribe()
  }

  editMapping(sfm: SalesforceMapping) {
    const dialogRef = this._dialog.open(FormModalComponent, {
      width: '40rem',
      data: { salesforceMapping: sfm, organization_id: this.organization.id },
    })

    dialogRef
      .afterClosed()
      .pipe(
        takeUntil(this._unsubscribeAll$),
        tap(() => {
          this.refreshMappings()
        }),
      )
      .subscribe()
  }

  columnName(column_id: number): string {
    if (!this.columns) {
      return ''
    }
    return this.columns.find((c) => column_id === c.id).display_name
  }

  toggleConsumerSecret(): void {
    this.consumerSecretHidden = !this.consumerSecretHidden
  }

  /** A backend error for a credential field from the last rejected save */
  fieldError(field: CredentialField): string | null {
    return (this.salesforceForm.controls.salesforceConfig.controls[field].getError('server') as string) ?? null
  }

  resetUpdateDate(): void {
    this.salesforceConfig.last_update_date = null
    this._salesforceService.update(this.organization.id, this.salesforceConfig, 'Reset Successful').subscribe((config) => {
      this.salesforceConfig = config
    })
  }

  testConnection(): void {
    this.testConnectionStatus = 'idle'
    this._salesforceService.test_connection(this.organization.id, this._credentials()).subscribe({
      next: () => {
        this.testConnectionStatus = 'success'
        this.testConnectionMessage = ''
      },
      error: (error: { message?: string }) => {
        this.testConnectionStatus = 'error'
        this.testConnectionMessage = error?.message || 'Connection failed'
      },
    })
  }

  toggleForm(): void {
    const enabled = this.salesforceForm.get('salesforce_enabled').value
    this.organization.salesforce_enabled = enabled
    this._organizationService.updateSettings(this.organization).subscribe()
    this._setFormEnabledState(enabled)
  }

  submit(): void {
    if (this.salesforceForm.valid) {
      this.organization.salesforce_enabled = this.salesforceForm.get('salesforce_enabled').value
      const config = this._configToSave()
      this._organizationService.updateSettings(this.organization).subscribe()
      const save$ = config.id
        ? this._salesforceService.update(this.organization.id, config)
        : this._salesforceService.create(this.organization.id, config)
      save$.subscribe({
        next: (savedConfig) => {
          this.salesforceConfig = savedConfig
        },
        error: (error: Partial<SalesforceConfigSaveError>) => {
          this._showFieldErrors(error?.fieldErrors ?? {})
        },
      })
    }
  }

  toggleBbForm(): void {
    const enabled = this.bbSalesforceForm.get('bb_salesforce_enabled').value
    this.organization.bb_salesforce_enabled = enabled
    this._organizationService.updateSettings(this.organization).subscribe()
    this._setBbFormEnabledState(enabled)
    if (enabled) {
      this._checkBbLoginStatus()
    }
  }

  toggleBbClientSecret(): void {
    this.bbClientSecretHidden = !this.bbClientSecretHidden
  }

  bbLogin(): void {
    this._bbSalesforceService.getLoginUrl(this.organization.id).subscribe((data) => {
      if (data.status === 'error') {
        this._snackBar.alert(data.response || 'Cannot login to Salesforce')
      } else if (data.url) {
        window.location.href = data.url
      }
    })
  }

  bbLogout(): void {
    this._bbSalesforceService.logout(this.organization.id).subscribe((data) => {
      if (data.status === 'success') {
        this.isLoggedIntoBbSalesforce = false
      }
    })
  }

  submitBb(): void {
    this.organization.bb_salesforce_enabled = this.bbSalesforceForm.get('bb_salesforce_enabled').value
    this._organizationService.updateSettings(this.organization).subscribe()
    const configValues = this.bbSalesforceForm.controls.bbSalesforceConfig.value
    // update_config endpoint handles upsert (create or update) using the org from query param
    this._bbSalesforceService.update(this.organization.id, configValues).subscribe((config) => {
      this.bbSalesforceConfig = config
    })
  }

  /** The credentials to test, as typed (a blank consumer secret tests the stored one) */
  private _credentials(): SalesforceCredentials {
    const { my_domain_url, consumer_key, consumer_secret } = this.salesforceForm.controls.salesforceConfig.getRawValue()
    return { my_domain_url: my_domain_url ?? '', consumer_key: consumer_key ?? '', consumer_secret }
  }

  /** The loaded config updated with the form's values (a blank consumer secret keeps the stored one) */
  private _configToSave(): SalesforceConfig {
    const config = { ...this.salesforceConfig }
    for (const field of Object.keys(this.salesforceForm.controls.salesforceConfig.controls)) {
      config[field] = this.salesforceForm.get(`salesforceConfig.${field}`).value
    }
    return config
  }

  /** Show the backend's errors for the credential fields with each field */
  private _showFieldErrors(fieldErrors: SalesforceConfigFieldErrors): void {
    for (const field of CREDENTIAL_FIELDS) {
      const messages = fieldErrors[field]
      if (messages?.length) {
        const control = this.salesforceForm.controls.salesforceConfig.controls[field]
        control.setErrors({ server: messages.join(' ') })
        control.markAsTouched()
      }
    }
  }

  private _clearFieldErrors(): void {
    for (const field of CREDENTIAL_FIELDS) {
      const control = this.salesforceForm.controls.salesforceConfig.controls[field]
      // The credential fields have no validators, so the backend's error is their only error
      if (control.hasError('server')) {
        control.setErrors(null)
      }
    }
  }

  private _checkBbLoginStatus(): void {
    this._bbSalesforceService.verifyToken(this.organization.id).subscribe({
      next: (response) => {
        this.isLoggedIntoBbSalesforce = response.valid
      },
      error: () => {
        this.isLoggedIntoBbSalesforce = false
      },
    })
  }

  private _setFormEnabledState(enabled: boolean): void {
    const fg = this.salesforceForm.get('salesforceConfig') as FormGroup
    for (const control of Object.values(fg.controls)) {
      // Only toggle controls whose state changes: enabling a control validates it again, which would clear the field
      // errors of a failed save when the organization is reloaded after saving
      if (enabled && control.disabled) {
        control.enable()
      } else if (!enabled && control.enabled) {
        control.disable()
      }
    }
  }

  private _setBbFormEnabledState(enabled: boolean): void {
    const fg = this.bbSalesforceForm.get('bbSalesforceConfig') as FormGroup
    for (const field of Object.keys(fg.controls)) {
      if (enabled) {
        this.bbSalesforceForm.get(`bbSalesforceConfig.${field}`).enable()
      } else {
        this.bbSalesforceForm.get(`bbSalesforceConfig.${field}`).disable()
      }
    }
  }
}
