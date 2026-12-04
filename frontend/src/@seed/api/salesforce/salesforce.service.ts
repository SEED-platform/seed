import type { HttpErrorResponse } from '@angular/common/http'
import { HttpClient } from '@angular/common/http'
import { inject, Injectable } from '@angular/core'
import type { Observable } from 'rxjs'
import { catchError, map, ReplaySubject, throwError } from 'rxjs'
import { ErrorService } from '@seed/services'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { UserService } from '../user'
import {
  type SalesforceConfig,
  type SalesforceConfigFieldErrors,
  type SalesforceConfigResponse,
  type SalesforceConfigSaveError,
  type SalesforceConfigsResponse,
  type SalesforceConnectionTestResponse,
  type SalesforceCredentials,
  type SalesforceMapping,
  type SalesforceMappingDeleteResponse,
  type SalesforceMappingResponse,
  type SalesforceMappingsResponse,
} from './salesforce.types'

@Injectable({ providedIn: 'root' })
export class SalesforceService {
  private _httpClient = inject(HttpClient)
  private _errorService = inject(ErrorService)
  private _snackBar = inject(SnackBarService)
  private _userService = inject(UserService)

  private _config = new ReplaySubject<SalesforceConfig>(1)
  private _mappings = new ReplaySubject<SalesforceMapping[]>(1)

  config$ = this._config.asObservable()
  mappings$ = this._mappings.asObservable()

  constructor() {
    // Fetch current org data whenever user org id changes
    this._userService.currentOrganizationId$.subscribe((organizationId) => {
      this.getConfig(organizationId).subscribe()
      this.getMappings(organizationId).subscribe()
    })
  }

  getConfig(organizationId: number): Observable<SalesforceConfigsResponse> {
    const url = `/api/v3/salesforce_configs/?organization_id=${organizationId}`
    return this._httpClient.get<SalesforceConfigsResponse>(url).pipe(
      map((response) => {
        if (response.salesforce_configs.length == 0) {
          this._config.next({} as SalesforceConfig)
        } else {
          this._config.next(response.salesforce_configs[0])
        }
        return response
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, 'Error fetching Salesforce config')
      }),
    )
  }

  getMappings(organizationId: number): Observable<SalesforceMappingsResponse> {
    const url = `/api/v3/salesforce_mappings/?organization_id=${organizationId}`
    return this._httpClient.get<SalesforceMappingsResponse>(url).pipe(
      map((response) => {
        this._mappings.next(response.salesforce_mappings)
        return response
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, 'Error fetching Salesforce mappings')
      }),
    )
  }

  create(organizationId: number, config: SalesforceConfig): Observable<SalesforceConfig> {
    const url = `/api/v3/salesforce_configs/?organization_id=${organizationId}`
    return this._httpClient.post<SalesforceConfigResponse>(url, this._writableFields(config)).pipe(
      map((response) => {
        this._config.next(response.salesforce_config)
        return response.salesforce_config
      }),
      catchError((error: HttpErrorResponse) => {
        return this._handleSaveError(error, 'Error creating Salesforce config')
      }),
    )
  }

  update(organizationId: number, config: SalesforceConfig, message?: string): Observable<SalesforceConfig> {
    const url = `/api/v3/salesforce_configs/${config.id}/?organization_id=${organizationId}`
    return this._httpClient.put<SalesforceConfigResponse>(url, this._writableFields(config)).pipe(
      map((response) => {
        this._snackBar.success(message || 'Salesforce configuration updated')
        this._config.next(response.salesforce_config)
        return response.salesforce_config
      }),
      catchError((error: HttpErrorResponse) => {
        return this._handleSaveError(error, 'Error updating Salesforce config')
      }),
    )
  }

  /**
   * Test connecting with credentials that may not be saved yet. A failure alerts and rethrows the backend's message,
   * which says what to fix (e.g., a missing consumer secret or an invalid My Domain URL).
   */
  test_connection(organizationId: number, credentials: SalesforceCredentials): Observable<SalesforceConnectionTestResponse> {
    const url = `/api/v3/salesforce_configs/salesforce_connection/?organization_id=${organizationId}`
    return this._httpClient.post<SalesforceConnectionTestResponse>(url, { salesforce_config: credentials }).pipe(
      map((response) => {
        this._snackBar.success('Salesforce Connection: Success')
        return response
      }),
      catchError((error: HttpErrorResponse) => {
        const message = this._backendMessage(error) ?? 'Connection failed'
        this._snackBar.alert(`Salesforce Connection Error: ${message}`)
        return throwError(() => new Error(message))
      }),
    )
  }

  createMapping(organizationId: number, mapping: Omit<SalesforceMapping, 'id'>): Observable<SalesforceMappingResponse> {
    const url = `/api/v3/salesforce_mappings/?organization_id=${organizationId}`
    return this._httpClient.post<SalesforceMappingResponse>(url, { ...mapping }).pipe(
      map((response) => {
        this._snackBar.success('Salesforce Mapping Created')
        return response
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, 'Error creating Salesforce mapping')
      }),
    )
  }

  updateMapping(organizationId: number, mapping: SalesforceMapping): Observable<SalesforceMappingResponse> {
    const url = `/api/v3/salesforce_mappings/${mapping.id}/?organization_id=${organizationId}`
    return this._httpClient.put<SalesforceMappingResponse>(url, { ...mapping }).pipe(
      map((response) => {
        this._snackBar.success('Salesforce Mapping Updated')
        return response
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, 'Error updating Salesforce mapping')
      }),
    )
  }

  deleteMapping(mapping: SalesforceMapping): Observable<SalesforceMappingDeleteResponse> {
    const url = `/api/v3/salesforce_mappings/${mapping.id}/?organization_id=${mapping.organization_id}`
    return this._httpClient.delete<SalesforceMappingDeleteResponse>(url).pipe(
      map((response) => {
        this._snackBar.success('Salesforce Mapping Removed')
        return response
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, `Salesforce Mapping could not be removed: ${error.message}`)
      }),
    )
  }

  /** The config without its read-only `consumer_secret_configured` */
  private _writableFields(config: SalesforceConfig): Omit<SalesforceConfig, 'consumer_secret_configured'> {
    const { consumer_secret_configured: _configured, ...writable } = config
    return writable
  }

  /**
   * Alert the field errors of a rejected save (e.g., an invalid My Domain URL) instead of its generic message, and
   * rethrow them so that the form can show each with its field
   */
  private _handleSaveError(error: HttpErrorResponse, defaultMessage: string): Observable<never> {
    const fieldErrors = this._fieldErrors(error)
    if (!fieldErrors) {
      return this._errorService.handleError(error, defaultMessage)
    }

    const message = Object.values(fieldErrors).flat().join(' ')
    this._snackBar.alert(`${defaultMessage}: ${message}`)
    const saveError: SalesforceConfigSaveError = Object.assign(new Error(message), { fieldErrors })
    return throwError(() => saveError)
  }

  /** The `errors` of an error response, e.g., `{ "errors": { "my_domain_url": ["..."] } }` */
  private _fieldErrors(error: HttpErrorResponse): SalesforceConfigFieldErrors | null {
    const errors = (error.error as { errors?: unknown } | null)?.errors
    if (!this._errorService.isObjOfArrayStrings(errors) || !Object.keys(errors).length) {
      return null
    }
    return errors
  }

  /** The `message` of an error response, e.g., `{ "status": "error", "message": "..." }` */
  private _backendMessage(error: HttpErrorResponse): string | null {
    const message = (error.error as { message?: unknown } | null)?.message
    return typeof message === 'string' && message ? message : null
  }
}
