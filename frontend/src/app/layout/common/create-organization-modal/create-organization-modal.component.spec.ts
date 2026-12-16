import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { MatDialogRef } from '@angular/material/dialog'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { NEVER, of, Subject } from 'rxjs'
import { OrganizationService, UserService } from '@seed/api'
import { AuthService } from 'app/core/auth/auth.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { CreateOrganizationModalComponent } from './create-organization-modal.component'

describe('CreateOrganizationModalComponent', () => {
  const close = vi.fn().mockName('close')
  const createOrganization = vi.fn().mockName('createOrganization')
  const reload = vi.fn().mockName('reload')
  const signOut = vi.fn().mockName('signOut')
  let dialogRef: { afterOpened: () => unknown; close: () => void; disableClose: boolean }
  let fixture: ComponentFixture<CreateOrganizationModalComponent>
  let response$: Subject<unknown>

  const button = (text: string) => {
    const buttons = [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')]
    return buttons.find(({ textContent }) => textContent.trim() === text)
  }
  const enterName = (name: string) => {
    const input = (fixture.nativeElement as HTMLElement).querySelector('input')
    input.value = name
    input.dispatchEvent(new Event('input'))
    fixture.detectChanges()
  }

  beforeEach(() => {
    dialogRef = { afterOpened: () => NEVER, close, disableClose: true }
    response$ = new Subject()
    close.mockReset()
    createOrganization.mockReset().mockReturnValue(response$)
    reload.mockReset()
    signOut.mockReset()
    vi.stubGlobal('location', { reload })
    TestBed.configureTestingModule({
      imports: [CreateOrganizationModalComponent, MatIconTestingModule, getTranslocoTestingModule()],
      providers: [
        { provide: AuthService, useValue: { signOut } },
        { provide: MatDialogRef, useValue: dialogRef },
        { provide: OrganizationService, useValue: { createOrganization } },
        { provide: UserService, useValue: { currentUser$: of({ id: 7 }) } },
      ],
    })
    fixture = TestBed.createComponent(CreateOrganizationModalComponent)
    fixture.detectChanges()
  })

  it('creates an organization owned by the user, then starts over with it', () => {
    enterName('  My Org ')
    button('Create Organization').click()
    fixture.detectChanges()

    expect(button('Create Organization').disabled).toBe(true)
    fixture.componentInstance.onSubmit() // pressing Enter again
    expect(createOrganization).toHaveBeenCalledExactlyOnceWith(7, 'My Org')
    expect(reload).not.toHaveBeenCalled()

    response$.next({})
    expect(reload).toHaveBeenCalledTimes(1)
  })

  it('can be submitted again after an error, such as a name that is taken', () => {
    enterName('My Org')
    button('Create Organization').click()
    response$.error(new Error('Organization name already exists'))
    fixture.detectChanges()

    expect(reload).not.toHaveBeenCalled()
    expect(button('Create Organization').disabled).toBe(false)
  })

  it('has the title that names the dialog', () => {
    const title = (fixture.nativeElement as HTMLElement).querySelector('#create-organization-title')

    expect(title?.textContent).toBe('Create an Organization to continue')
  })

  it('requires a name', () => {
    for (const name of ['', '   ']) {
      enterName(name)
      expect(button('Create Organization').disabled).toBe(true)
    }
  })

  it('has a close button only when the dialog can be closed', () => {
    const closeButton = () => (fixture.nativeElement as HTMLElement).querySelector<HTMLButtonElement>('button[aria-label="Close"]')
    expect(closeButton()).toBeNull()

    dialogRef.disableClose = false
    fixture = TestBed.createComponent(CreateOrganizationModalComponent)
    fixture.detectChanges()
    closeButton().click()

    expect(close).toHaveBeenCalledTimes(1)
  })

  it('lets users sign out instead', () => {
    button('Sign out').click()

    expect(signOut).toHaveBeenCalledTimes(1)
  })
})
