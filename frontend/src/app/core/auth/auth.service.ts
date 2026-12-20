import type { HttpErrorResponse } from '@angular/common/http'
import { HttpClient } from '@angular/common/http'
import { inject, Injectable } from '@angular/core'
import { Router } from '@angular/router'
import type { Observable } from 'rxjs'
import { catchError, from, map, of, tap, throwError } from 'rxjs'
import { AuthUtils } from 'app/core/auth/auth.utils'
import type { TokenResponse } from './auth.types'

@Injectable({ providedIn: 'root' })
export class AuthService {
  private _httpClient = inject(HttpClient)
  private _router = inject(Router)

  // The first user whose data this page loaded; the services keep it until the page is loaded again (see `initialDataResolver`)
  pageUserId?: number

  get accessToken(): string {
    return localStorage.getItem('accessToken') ?? ''
  }

  set accessToken(token: string) {
    localStorage.setItem('accessToken', token)
  }

  get refreshToken(): string {
    return localStorage.getItem('refreshToken') ?? ''
  }

  set refreshToken(token: string) {
    localStorage.setItem('refreshToken', token)
  }

  // TODO
  forgotPassword(email: string): Observable<unknown> {
    return this._httpClient.post('api/auth/forgot-password', email)
  }

  // TODO
  resetPassword(password: string): Observable<unknown> {
    return this._httpClient.post('api/auth/reset-password', password)
  }

  signIn(credentials: { username: string; password: string; otp_token?: string }): Observable<TokenResponse> {
    // Strip empty otp_token so the backend treats a blank field as absent
    const payload: Record<string, string> = { username: credentials.username, password: credentials.password }
    if (credentials.otp_token) payload.otp_token = credentials.otp_token

    return this._httpClient.post<TokenResponse>('/api/token/', payload).pipe(
      tap((response) => {
        if (response.access && response.refresh) {
          this.handleTokenResponse({ access: response.access, refresh: response.refresh })
        }
      }),
    )
  }

  refreshAccessToken(): Observable<boolean> {
    return this._httpClient.post<TokenResponse>('/api/token/refresh/', { refresh: this.refreshToken }).pipe(
      map((response) => {
        // The refresh endpoint always returns access + refresh tokens (no 2FA challenge).
        this.handleTokenResponse(response as { access: string; refresh: string })
        return true
      }),
    )
  }

  handleTokenResponse(response: { access: string; refresh: string }) {
    this.accessToken = response.access
    this.refreshToken = response.refresh
  }

  signOut(): Observable<boolean> {
    this._removeTokens()
    return from(this._router.navigate(['sign-in']))
  }

  // TODO
  signUp(user: { email?: string; password?: string; terms?: boolean }): Observable<unknown> {
    return this._httpClient.post('api/auth/sign-up', user)
  }

  isAuthenticated(): Observable<boolean> {
    if (!AuthUtils.isTokenExpired(this.accessToken)) return of(true)
    if (!this.accessToken || AuthUtils.isTokenExpired(this.refreshToken)) return of(false)

    const { refreshToken } = this
    return this.refreshAccessToken().pipe(
      catchError((error: HttpErrorResponse) => {
        if (error.status !== 401) return throwError(() => error)
        // Someone signed in or out meanwhile, e.g., in another tab, so check the current tokens instead
        if (this.refreshToken !== refreshToken) return this.isAuthenticated()
        // The server ended the session, e.g., because its signing key changed
        this._removeTokens()
        return of(false)
      }),
    )
  }

  private _removeTokens() {
    localStorage.removeItem('accessToken')
    localStorage.removeItem('refreshToken')
  }
}
