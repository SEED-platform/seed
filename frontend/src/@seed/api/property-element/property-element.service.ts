import type { HttpErrorResponse } from '@angular/common/http'
import { HttpClient } from '@angular/common/http'
import { inject, Injectable } from '@angular/core'
import { TranslocoService } from '@jsverse/transloco'
import type { Observable } from 'rxjs'
import { catchError } from 'rxjs'
import { ErrorService } from '@seed/services'
import type { PropertyElement } from './property-element.types'

@Injectable({ providedIn: 'root' })
export class PropertyElementService {
  private _httpClient = inject(HttpClient)
  private _errorService = inject(ErrorService)
  private _transloco = inject(TranslocoService)

  getElements(orgId: number, propertyId: number): Observable<PropertyElement[]> {
    const url = `/api/v3/properties/${propertyId}/elements/`
    return this._httpClient.get<PropertyElement[]>(url, { params: { organization_id: orgId } }).pipe(
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error fetching building elements'))
      }),
    )
  }
}
