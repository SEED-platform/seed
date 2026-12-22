import { Component, signal } from '@angular/core'
import { TestBed } from '@angular/core/testing'
import { MatDialog, MatDialogRef } from '@angular/material/dialog'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { provideTransloco } from '@jsverse/transloco'
import { EMPTY } from 'rxjs'
import { ModalHeaderComponent } from './modal-header.component'
import type { ModalIconColor } from './modal.types'

@Component({
  imports: [ModalHeaderComponent],
  template: `
    <div>
      <seed-modal-header [close]="close" title="Edit" titleIcon="fa-solid:pen"></seed-modal-header>
      <input id="first-field" />
    </div>
  `,
})
class HostComponent {
  close = vi.fn().mockName('close')
}

@Component({
  imports: [ModalHeaderComponent],
  template: `
    <seed-modal-header
      [iconColor]="iconColor()"
      [showClose]="showClose()"
      [subtitle]="subtitle()"
      [titleIcon]="titleIcon()"
      title="Delete label"
    ></seed-modal-header>
  `,
})
class DefaultsHostComponent {
  iconColor = signal<ModalIconColor>('primary')
  showClose = signal(true)
  subtitle = signal<string | undefined>(undefined)
  titleIcon = signal<string | undefined>('heroicons-outline:exclamation-triangle')
}

const transloco = provideTransloco({ config: { availableLangs: ['en_US'], defaultLang: 'en_US' } })

describe('ModalHeaderComponent', () => {
  it('renders the close control as a labeled button that hands initial focus to the dialog body', () => {
    TestBed.configureTestingModule({
      imports: [HostComponent, MatIconTestingModule],
      providers: [transloco],
    })
    const fixture = TestBed.createComponent(HostComponent)
    document.body.appendChild(fixture.nativeElement as HTMLElement)
    fixture.detectChanges()
    const host = fixture.nativeElement as HTMLElement
    const button = host.querySelector<HTMLButtonElement>('seed-modal-header button')

    expect(button.type).toBe('button')
    expect(button.getAttribute('aria-label')).toBe('Close')

    button.click()

    expect(fixture.componentInstance.close).toHaveBeenCalled()

    // jsdom has no layout, so give both controls a box to pass the CDK's visibility check
    const firstField = host.querySelector<HTMLInputElement>('#first-field')
    const box = [new DOMRect()] as unknown as DOMRectList
    vi.spyOn(button, 'getClientRects').mockReturnValue(box)
    vi.spyOn(firstField, 'getClientRects').mockReturnValue(box)
    button.focus()
    const header = fixture.debugElement.query((de) => de.componentInstance instanceof ModalHeaderComponent)
      .componentInstance as ModalHeaderComponent
    header.moveInitialFocusPastClose()

    expect(document.activeElement).toBe(firstField)
    fixture.destroy()
  })

  it('names the dialog that it is in', async () => {
    TestBed.configureTestingModule({
      imports: [HostComponent, MatIconTestingModule],
      providers: [transloco],
    })
    const dialog = TestBed.inject(MatDialog)
    dialog.open(HostComponent)

    await vi.waitFor(() => {
      const container = document.querySelector('mat-dialog-container')
      expect(document.getElementById(container.getAttribute('aria-labelledby'))?.textContent.trim()).toBe('Edit')
    })
    dialog.closeAll()
  })

  describe('without a close callback', () => {
    const dialogRef = { afterOpened: () => EMPTY, close: vi.fn(), disableClose: false }

    function setup() {
      TestBed.configureTestingModule({
        imports: [DefaultsHostComponent, MatIconTestingModule],
        providers: [transloco, { provide: MatDialogRef, useValue: dialogRef }],
      })
      const fixture = TestBed.createComponent(DefaultsHostComponent)
      fixture.detectChanges()
      return { fixture, host: fixture.nativeElement as HTMLElement }
    }

    beforeEach(() => {
      dialogRef.close.mockClear()
      dialogRef.disableClose = false
    })

    it('closes the dialog with no result', () => {
      const { host } = setup()

      host.querySelector<HTMLButtonElement>('button[aria-label="Close"]').click()

      expect(dialogRef.close).toHaveBeenCalledWith()
    })

    it('hides the close button when showClose is false', () => {
      const { fixture, host } = setup()
      fixture.componentInstance.showClose.set(false)
      fixture.detectChanges()

      expect(host.querySelector('button')).toBeNull()
    })

    it('has no close button when the dialog cannot be dismissed', () => {
      dialogRef.disableClose = true
      const { host } = setup()

      expect(host.querySelector('button')).toBeNull()
    })

    it('colors the icon badge and omits it without an icon', () => {
      const { fixture, host } = setup()
      const badge = () => host.querySelector('[aria-hidden="true"].rounded-full')

      expect(badge().classList).toContain('bg-primary-100')

      fixture.componentInstance.iconColor.set('warn')
      fixture.detectChanges()

      expect(badge().classList).toContain('bg-warn-100')
      expect(badge().classList).toContain('dark:bg-warn-600')
      expect(badge().classList).not.toContain('bg-primary-100')

      fixture.componentInstance.titleIcon.set(undefined)
      fixture.detectChanges()

      expect(badge()).toBeNull()
    })

    it('shows the subtitle under the title only when set', () => {
      const { fixture, host } = setup()

      expect(host.querySelector('.text-secondary:not(mat-icon)')).toBeNull()

      fixture.componentInstance.subtitle.set('Labels in use are removed from their records')
      fixture.detectChanges()

      expect(host.querySelector('h2').textContent.trim()).toBe('Delete label')
      expect(host.querySelector('h2 + .text-secondary').textContent.trim()).toBe('Labels in use are removed from their records')
    })
  })
})
