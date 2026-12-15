import type { HttpErrorResponse } from '@angular/common/http'
import { HttpClient } from '@angular/common/http'
import { inject, Injectable } from '@angular/core'
import { TranslocoService } from '@jsverse/transloco'
import type { Observable } from 'rxjs'
import { BehaviorSubject, catchError, map, take, tap } from 'rxjs'
import { ErrorService } from '@seed/services'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { UserService } from '../user'
import type { Cycle, CycleResponse, CyclesResponse } from './cycle.types'

@Injectable({ providedIn: 'root' })
export class CycleService {
  private _httpClient = inject(HttpClient)
  private _userService = inject(UserService)
  private _snackBar = inject(SnackBarService)
  private _errorService = inject(ErrorService)
  private _transloco = inject(TranslocoService)
  private _cycles = new BehaviorSubject<Cycle[]>([])
  orgId: number

  cycles$ = this._cycles.asObservable()

  constructor() {
    this._userService.currentOrganizationId$
      .pipe(
        tap((orgId) => {
          this.orgId = orgId
          this.getCycles(orgId)
        }),
      )
      .subscribe()
  }

  getCycles(orgId: number) {
    this.fetchCycles(orgId).subscribe()
  }

  fetchCycles(orgId: number): Observable<Cycle[]> {
    const url = `/api/v3/cycles/?organization_id=${orgId}`
    return this._httpClient.get<CyclesResponse>(url).pipe(
      map(({ cycles }) => cycles),
      tap((cycles) => {
        // Ignore a late response for an organization that is no longer current
        if (orgId === this.orgId) this._cycles.next(cycles)
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error fetching cycles'))
      }),
    )
  }

  getCycle(orgId: number, cycleId: number): Observable<Cycle> {
    const url = `/api/v3/cycles/${cycleId}?organization_id=${orgId}`
    return this._httpClient.get<CycleResponse>(url).pipe(
      take(1),
      map(({ cycles }) => cycles),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error fetching cycles'))
      }),
    )
  }

  post({ data, orgId }): Observable<CycleResponse | null> {
    const url = `/api/v3/cycles/?organization_id=${orgId}`
    return this._httpClient.post<CycleResponse>(url, data).pipe(
      tap((response) => {
        this._snackBar.success(this._transloco.translate('Created Cycle {{cycleName}}', { cycleName: response.cycles.name }))
        this.getCycles(orgId as number)
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error creating cycle'))
      }),
    )
  }

  put({ data, id, orgId }): Observable<CycleResponse | null> {
    const url = `/api/v3/cycles/${id}/?organization_id=${orgId}`
    return this._httpClient.put<CycleResponse>(url, data).pipe(
      tap((response) => {
        this._snackBar.success(this._transloco.translate('Updated Cycle {{cycleName}}', { cycleName: response.cycles.name }))
        this.getCycles(orgId as number)
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error updating cycle'))
      }),
    )
  }

  delete(id: number, orgId: number) {
    const url = `/api/v3/cycles/${id}/?organization_id=${orgId}`
    return this._httpClient.delete(url).pipe(
      tap(() => {
        this.getCycles(orgId)
      }),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error deleting cycle'))
      }),
    )
  }
}
