import { HttpErrorResponse } from '@angular/common/http'
import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { ActivatedRoute, Router } from '@angular/router'
import { of, throwError } from 'rxjs'
import type { Mock } from 'vitest'
import { ConfigService } from '@seed/api'
import { TermsService } from '@seed/services'
import { AuthService } from 'app/core/auth/auth.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { AuthSignInComponent } from './sign-in.component'

describe('AuthSignInComponent Data Terms', () => {
  it('opens from a button that does not toggle the checkbox', () => {
    const showTermsOfService = vi.fn().mockName('showTermsOfService')
    TestBed.configureTestingModule({
      imports: [AuthSignInComponent, MatIconTestingModule, getTranslocoTestingModule()],
      providers: [
        { provide: ActivatedRoute, useValue: {} },
        { provide: Router, useValue: {} },
        { provide: ConfigService, useValue: { config$: of({ allow_signup: false }) } },
        { provide: AuthService, useValue: {} },
        { provide: TermsService, useValue: { hasAcceptedTerms: () => false, showTermsOfService } },
      ],
    })
    const fixture = TestBed.createComponent(AuthSignInComponent)
    fixture.detectChanges()
    const page = fixture.nativeElement as HTMLElement

    // Links without an href can't be reached with the keyboard
    const button = page.querySelector<HTMLButtonElement>('button#terms-link')
    button.click()

    expect(showTermsOfService).toHaveBeenCalledTimes(1)
    expect(fixture.componentInstance.signInForm.value.terms).toBe(false)
    expect(button.closest('mat-checkbox')).toBeNull()
    // The checkbox is still named by the whole sentence
    const checkbox = page.querySelector('mat-checkbox input')
    const names = checkbox.getAttribute('aria-labelledby').split(' ')
    expect(names.map((id) => page.querySelector(`#${id}`)?.textContent.trim())).toEqual(['I agree with the', 'Data Terms'])
  })
})

describe('AuthSignInComponent', () => {
  let fixture: ComponentFixture<AuthSignInComponent>
  let component: AuthSignInComponent
  let hasAcceptedTerms: Mock
  let recordTermsAcceptance: Mock
  let signIn: Mock
  let navigateByUrl: Mock

  beforeEach(async () => {
    hasAcceptedTerms = vi.fn().mockName('hasAcceptedTerms').mockReturnValue(false)
    recordTermsAcceptance = vi.fn().mockName('recordTermsAcceptance')
    signIn = vi
      .fn()
      .mockName('signIn')
      .mockReturnValue(of({ access: 'access', refresh: 'refresh' }))
    navigateByUrl = vi.fn().mockName('navigateByUrl').mockResolvedValue(true)

    await TestBed.configureTestingModule({
      imports: [AuthSignInComponent, getTranslocoTestingModule()],
      providers: [
        { provide: ActivatedRoute, useValue: { snapshot: { queryParamMap: { get: () => null } } } },
        { provide: Router, useValue: { navigateByUrl } },
        { provide: ConfigService, useValue: { config$: of({ allow_signup: false }) } },
        { provide: AuthService, useValue: { signIn } },
        {
          provide: TermsService,
          useValue: { hasAcceptedTerms, recordTermsAcceptance, showTermsOfService: vi.fn().mockName('showTermsOfService') },
        },
      ],
    })
      .overrideComponent(AuthSignInComponent, { set: { template: '' } })
      .compileComponents()
  })

  afterEach(() => {
    fixture?.destroy()
  })

  function createComponent(): void {
    fixture = TestBed.createComponent(AuthSignInComponent)
    component = fixture.componentInstance
    fixture.detectChanges()
  }

  it('lets the user sign in again if something cancels the navigation after signing in', async () => {
    navigateByUrl.mockResolvedValue(false)
    createComponent()
    component.signInForm.setValue({ email: 'user@example.com', password: 'password', terms: true })

    component.signIn()
    expect(component.signInForm.disabled).toBe(true)

    await fixture.whenStable()
    expect(component.signInForm.enabled).toBe(true)

    // Also after the two-factor step, which starts over
    signIn.mockReturnValueOnce(of({ two_factor_required: true, two_factor_method: 'token' }))
    component.signIn()
    component.otpForm.setValue({ otp_token: '123456' })
    component.submitOtp()
    await fixture.whenStable()
    expect(component.twoFactorStep).toBe(false)
    expect(component.otpForm.enabled).toBe(true)
  })

  it('requires terms acceptance when the cached acceptance has expired', () => {
    createComponent()
    component.signInForm.patchValue({ email: 'user@example.com', password: 'password' })

    expect(component.termsPreviouslyAccepted).toBe(false)
    expect(component.signInForm.invalid).toBe(true)

    component.signInForm.controls.terms.setValue(true)
    expect(component.signInForm.valid).toBe(true)
  })

  it('uses a current cached acceptance without recording a new timestamp', () => {
    hasAcceptedTerms.mockReturnValue(true)
    createComponent()
    component.signInForm.setValue({ email: 'user@example.com', password: 'password', terms: true })

    component.signIn()

    expect(recordTermsAcceptance).not.toHaveBeenCalled()
    expect(navigateByUrl).toHaveBeenCalledExactlyOnceWith('/signed-in-redirect')
  })

  it('records a new acceptance after sign-in succeeds', () => {
    createComponent()
    component.signInForm.setValue({ email: 'user@example.com', password: 'password', terms: true })

    component.signIn()

    expect(recordTermsAcceptance).toHaveBeenCalledTimes(1)
    expect(component.termsPreviouslyAccepted).toBe(true)
    expect(navigateByUrl).toHaveBeenCalledExactlyOnceWith('/signed-in-redirect')
  })

  it('waits for successful two-factor verification before recording acceptance', () => {
    signIn
      .mockReturnValueOnce(of({ two_factor_required: true, two_factor_method: 'email' }))
      .mockReturnValueOnce(of({ access: 'access', refresh: 'refresh' }))
    createComponent()
    component.signInForm.setValue({ email: 'user@example.com', password: 'password', terms: true })

    component.signIn()
    expect(recordTermsAcceptance).not.toHaveBeenCalled()

    component.otpForm.controls.otp_token.setValue('123456')
    component.submitOtp()

    expect(recordTermsAcceptance).toHaveBeenCalledTimes(1)
    expect(navigateByUrl).toHaveBeenCalledExactlyOnceWith('/signed-in-redirect')
  })

  it('tells the user to wait when sign-ins are rate limited or locked out', () => {
    signIn
      .mockReturnValueOnce(throwError(() => new HttpErrorResponse({ status: 429 })))
      .mockReturnValueOnce(throwError(() => new HttpErrorResponse({ status: 401 })))
    createComponent()

    for (const message of ['Too many attempts. Please wait a few minutes before trying again.', 'Incorrect email or password']) {
      component.signInForm.setValue({ email: 'user@example.com', password: 'password', terms: true })
      component.signIn()
      expect(component.alert.message).toBe(message)
    }
  })
})

describe('AuthSignInComponent links', () => {
  it("uses Django's sign-up, password reset, and legacy UI pages", () => {
    TestBed.configureTestingModule({
      imports: [AuthSignInComponent, MatIconTestingModule, getTranslocoTestingModule()],
      providers: [
        { provide: ActivatedRoute, useValue: {} },
        { provide: Router, useValue: {} },
        { provide: ConfigService, useValue: { config$: of({ allow_signup: true }) } },
        { provide: AuthService, useValue: {} },
        { provide: TermsService, useValue: { hasAcceptedTerms: () => false } },
      ],
    })
    const fixture = TestBed.createComponent(AuthSignInComponent)
    fixture.detectChanges()

    const links = [...(fixture.nativeElement as HTMLElement).querySelectorAll('a[href]')]
    expect(links.map((link) => [link.textContent, link.getAttribute('href')])).toEqual([
      ['Sign up', '/accounts/create/'],
      ['Forgot password?', '/accounts/password/reset/'],
      ['Switch to Legacy UI', '/switch-ui/legacy/'],
    ])
  })
})
