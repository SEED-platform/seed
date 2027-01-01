import { HttpErrorResponse } from '@angular/common/http'
import { TestBed } from '@angular/core/testing'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { provideNoopAnimations } from '@angular/platform-browser/animations'
import type { Observable } from 'rxjs'
import { EMPTY, Subject } from 'rxjs'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import type { DeleteModalData } from './delete-modal.component'
import { DeleteModalComponent } from './delete-modal.component'

const TRANSLATIONS = {
  'Are you sure you want to delete {{model}} {{instance}}? This action cannot be undone.':
    'Are you sure you want to delete {{model}} {{instance}}? This action cannot be undone.',
  'Are you sure you want to delete {{model}}? This action cannot be undone.':
    'Are you sure you want to delete {{model}}? This action cannot be undone.',
  Cancel: 'Cancel',
  Delete: 'Delete',
  'Delete {{model}}': 'Delete {{model}}',
}

describe('DeleteModalComponent', () => {
  const dialogRef = { afterOpened: () => EMPTY, close: vi.fn(), disableClose: false }

  function setup(data: DeleteModalData) {
    dialogRef.close.mockClear()
    dialogRef.disableClose = false
    TestBed.configureTestingModule({
      imports: [DeleteModalComponent, MatIconTestingModule, getTranslocoTestingModule(TRANSLATIONS)],
      providers: [
        // eslint-disable-next-line @typescript-eslint/no-deprecated -- seed-alert still animates with @angular/animations triggers
        provideNoopAnimations(),
        { provide: MAT_DIALOG_DATA, useValue: data },
        { provide: MatDialogRef, useValue: dialogRef },
      ],
    })
    const fixture = TestBed.createComponent(DeleteModalComponent)
    fixture.detectChanges()
    const host = fixture.nativeElement as HTMLElement
    const buttons = () => Array.from(host.querySelectorAll<HTMLButtonElement>('mat-dialog-actions button'))
    return { fixture, host, buttons }
  }

  it('asks for confirmation with Cancel before Delete', () => {
    const { host, buttons } = setup({ instance: 'Retrofit', model: 'Label' })

    expect(host.querySelector('h2').textContent.trim()).toBe('Delete Label')
    expect(host.querySelector('mat-dialog-content').textContent).toContain('Are you sure you want to delete label Retrofit?')
    expect(buttons().map((button) => button.textContent.trim())).toEqual(['Cancel', 'Delete'])
  })

  it('leaves no space before the question mark without an instance', () => {
    const { host } = setup({ instance: '', model: '1 Property' })

    expect(host.querySelector('h2').textContent.trim()).toBe('Delete 1 Property')
    expect(host.querySelector('mat-dialog-content').textContent).toContain('Are you sure you want to delete 1 property? This action')
  })

  it('keeps acronyms uppercase in the body', () => {
    const { host } = setup({ instance: 'ABC', model: 'UBID' })

    expect(host.querySelector('mat-dialog-content').textContent).toContain('Are you sure you want to delete UBID ABC?')
  })

  it('closes with false on Cancel', () => {
    const { buttons } = setup({ instance: 'Retrofit', model: 'Label' })

    buttons()[0].click()

    expect(dialogRef.close).toHaveBeenCalledWith(false)
  })

  it('closes with true right away without an action', () => {
    const { buttons } = setup({ instance: 'Retrofit', model: 'Label' })

    buttons()[1].click()

    expect(dialogRef.close).toHaveBeenCalledWith(true)
  })

  describe('with an action', () => {
    let request$: Subject<unknown>
    let action: () => Observable<unknown>

    beforeEach(() => {
      request$ = new Subject<unknown>()
      action = vi.fn(() => request$.asObservable())
    })

    it('shows progress while deleting and closes with true once it succeeds', () => {
      const { fixture, host, buttons } = setup({ instance: 'Retrofit', model: 'Label', action })

      buttons()[1].click()
      fixture.detectChanges()

      expect(action).toHaveBeenCalledOnce()
      expect(host.querySelector('mat-progress-bar')).not.toBeNull()
      expect(buttons().every((button) => button.disabled)).toBe(true)
      expect(dialogRef.disableClose).toBe(true)
      expect(dialogRef.close).not.toHaveBeenCalled()

      request$.next({ status: 'success' })

      expect(dialogRef.close).toHaveBeenCalledWith(true)
    })

    it('shows the error and stays open when it fails', () => {
      const { fixture, host, buttons } = setup({ instance: 'Retrofit', model: 'Label', action })

      buttons()[1].click()
      request$.error(new HttpErrorResponse({ status: 400, error: { message: 'Label is in use' } }))
      fixture.detectChanges()

      expect(dialogRef.close).not.toHaveBeenCalled()
      expect(dialogRef.disableClose).toBe(false)
      expect(host.querySelector('mat-progress-bar')).toBeNull()
      expect(host.querySelector('seed-alert').textContent).toContain('Label is in use')
      expect(buttons().every((button) => !button.disabled)).toBe(true)
    })

    it("shows the message of an error that the action's service already made readable", () => {
      const { fixture, host, buttons } = setup({ instance: 'Retrofit', model: 'Label', action })

      buttons()[1].click()
      request$.error(new Error('Cycle has inventory'))
      fixture.detectChanges()

      expect(host.querySelector('seed-alert').textContent).toContain('Cycle has inventory')
    })

    it('ignores the header close button while deleting', () => {
      const { fixture, host, buttons } = setup({ instance: 'Retrofit', model: 'Label', action })

      buttons()[1].click()
      fixture.detectChanges()
      host.querySelector<HTMLButtonElement>('seed-modal-header button').click()

      expect(dialogRef.close).not.toHaveBeenCalled()
    })
  })
})
