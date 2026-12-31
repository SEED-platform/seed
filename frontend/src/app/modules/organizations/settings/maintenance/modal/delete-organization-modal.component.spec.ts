import { provideHttpClient } from '@angular/common/http'
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing'
import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { provideNoopAnimations } from '@angular/platform-browser/animations'
import { EMPTY, of, throwError } from 'rxjs'
import type { ProgressStatus } from '@seed/api'
import { OrganizationService } from '@seed/api'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { DeleteOrganizationModalComponent } from './delete-organization-modal.component'

describe('DeleteOrganizationModalComponent', () => {
  let fixture: ComponentFixture<DeleteOrganizationModalComponent>
  let component: DeleteOrganizationModalComponent
  let http: HttpTestingController

  const close = vi.fn().mockName('close')
  const deleteOrganization = vi.fn().mockName('deleteOrganization')
  const snackBar = { alert: vi.fn().mockName('alert'), success: vi.fn().mockName('success') }

  const element = () => fixture.nativeElement as HTMLElement
  const submitButton = () => element().querySelector<HTMLButtonElement>('button[type=submit]')

  const typeName = (name: string) => {
    const input = element().querySelector('input')
    input.value = name
    input.dispatchEvent(new Event('input'))
    fixture.detectChanges()
  }

  const submit = () => {
    typeName('My Org')
    submitButton().click()
    fixture.detectChanges()
  }

  // Advances to the next poll and returns its request
  const nextPoll = () => {
    vi.advanceTimersByTime(750)
    return http.expectOne('/api/v3/progress/progress-key/')
  }

  const respond = (status: ProgressStatus, progress: number) => {
    nextPoll().flush({ status, progress })
    fixture.detectChanges()
  }

  beforeEach(() => {
    vi.useFakeTimers()
    vi.clearAllMocks()
    deleteOrganization.mockReturnValue(of({ progress_key: 'progress-key' }))

    TestBed.configureTestingModule({
      imports: [DeleteOrganizationModalComponent, MatIconTestingModule, getTranslocoTestingModule()],
      providers: [
        provideHttpClient(),
        provideHttpClientTesting(),
        // eslint-disable-next-line @typescript-eslint/no-deprecated -- seed-alert still animates with @angular/animations triggers
        provideNoopAnimations(),
        { provide: MAT_DIALOG_DATA, useValue: { organization: { id: 7, name: 'My Org' } } },
        { provide: MatDialogRef, useValue: { afterOpened: () => EMPTY, close } },
        { provide: OrganizationService, useValue: { deleteOrganization } },
        { provide: SnackBarService, useValue: snackBar },
      ],
    })
    http = TestBed.inject(HttpTestingController)
    fixture = TestBed.createComponent(DeleteOrganizationModalComponent)
    component = fixture.componentInstance
    fixture.detectChanges()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('requires the organization name before deleting', () => {
    for (const name of ['', 'My', 'My Org 2']) {
      typeName(name)
      expect(submitButton().disabled).toBe(true)
      component.onSubmit()
    }
    expect(deleteOrganization).not.toHaveBeenCalled()

    typeName(' my org ')
    expect(submitButton().disabled).toBe(false)
  })

  it('waits for the final status, since the progress reaches 100% before the organization is deleted', () => {
    submit()
    expect(deleteOrganization).toHaveBeenCalledExactlyOnceWith(7)
    expect(element().querySelector('seed-progress-bar')).not.toBeNull()

    respond('running', 100)
    respond('waiting', 0)
    expect(close).not.toHaveBeenCalled()

    respond('success', 100)
    expect(snackBar.success).toHaveBeenCalledTimes(1)
    expect(close).toHaveBeenCalledExactlyOnceWith(true)
  })

  it('reports a failed deletion and returns to the form, keeping focus in the dialog', () => {
    document.body.append(element())
    submit()
    expect(document.activeElement).toBe(element().querySelector('[role=status]'))
    respond('error', 100)

    expect(snackBar.alert).toHaveBeenCalledExactlyOnceWith('Error deleting organization')
    expect(close).not.toHaveBeenCalled()
    expect(submitButton().disabled).toBe(false)
    expect(document.activeElement).toBe(element().querySelector('input'))

    // A retry starts from 0% again
    submitButton().click()
    expect(component.progress()).toBe(0)
  })

  it('says that the progress is unknown and returns to the form if polling fails', () => {
    submit()
    nextPoll().flush(null, { status: 401, statusText: 'Unauthorized' })
    fixture.detectChanges()

    expect(snackBar.alert).toHaveBeenCalledTimes(1)
    expect(snackBar.alert.mock.lastCall[0]).toContain('Progress check failed')
    expect(close).not.toHaveBeenCalled()
    expect(submitButton().disabled).toBe(false)
  })

  it('returns to the form without polling if the deletion cannot start', () => {
    deleteOrganization.mockReturnValue(throwError(() => new Error('403')))
    submit()
    vi.advanceTimersByTime(750)

    http.expectNone('/api/v3/progress/progress-key/')
    expect(close).not.toHaveBeenCalled()
    expect(submitButton().disabled).toBe(false)
  })
})
