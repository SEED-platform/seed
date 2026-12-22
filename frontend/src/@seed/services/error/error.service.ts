import type { HttpErrorResponse } from '@angular/common/http'
import { inject, Injectable } from '@angular/core'
import { throwError } from 'rxjs'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'

@Injectable({ providedIn: 'root' })
export class ErrorService {
  private _snackBar = inject(SnackBarService)

  handleError(error: HttpErrorResponse, defaultMessage: string) {
    const errorMessage = this.formatErrorData(this.getErrorData(error, defaultMessage)) || defaultMessage
    this._snackBar.alert(errorMessage)
    // Rethrow the message the user saw (not Angular's "Http failure response for ..." text), so callers can show it too
    return throwError(() => new Error(errorMessage))
  }

  getErrorData(error: HttpErrorResponse, defaultMessage: string) {
    // Handle different error response structures
    const err = this._parseJsonText(error.error)
    const status = error.status ? `${error.status}: ` : ''

    const isStr = typeof err === 'string'

    // An HTML error page (from Django or nginx) or a very long body isn't readable, so return the default message
    if (isStr && (err.length > 1000 || err.trimStart().startsWith('<'))) {
      return `${status}${defaultMessage}`
    }
    if (isStr) return err
    if (Array.isArray(err)) return err as unknown[]

    const isObj = typeof err === 'object' && err !== null
    if (isObj) {
      const e = err as Record<string, unknown>
      // Fall back to DRF's { detail: '...' } and to a body of serializer field errors like { name: ['...'] }
      return e.message ?? e.error ?? e.errors ?? e.detail ?? (this._isFieldErrors(e) ? e : null)
    }

    return `${status}${defaultMessage}`
  }

  // Show plain messages as is, and field errors like { name: ['This field is required.'] } as 'name: This field is required.'
  formatErrorData(data: unknown): string | null {
    if (this._isStringOrStrings(data)) return [data].flat().join(' ')
    if (typeof data !== 'object' || data === null) return null

    const entries = Object.entries(data)
    if (!entries.every(([, value]) => this._isStringOrStrings(value))) return null
    return entries
      .map(([key, value]) => {
        const message = [value].flat().join(' ')
        return key === 'non_field_errors' ? message : `${key}: ${message}`
      })
      .join(' ')
  }

  // A request for text (responseType: 'text') gets a JSON error body as a string, so read the JSON it holds
  private _parseJsonText(body: unknown): unknown {
    if (typeof body !== 'string' || !/^\s*[[{]/.test(body)) return body
    try {
      return JSON.parse(body) as unknown
    } catch {
      return body
    }
  }

  private _isFieldErrors(data: Record<string, unknown>): boolean {
    const values = Object.values(data)
    return values.length > 0 && values.every((value) => Array.isArray(value) && this._isStringOrStrings(value))
  }

  private _isStringOrStrings(value: unknown): value is string | string[] {
    return typeof value === 'string' || (Array.isArray(value) && value.every((item) => typeof item === 'string'))
  }
}
