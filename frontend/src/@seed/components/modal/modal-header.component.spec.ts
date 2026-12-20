import { Component } from '@angular/core'
import { TestBed } from '@angular/core/testing'
import { MatDialog } from '@angular/material/dialog'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { provideTransloco } from '@jsverse/transloco'
import { ModalHeaderComponent } from './modal-header.component'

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

describe('ModalHeaderComponent', () => {
  it('renders the close control as a labeled button that hands initial focus to the dialog body', () => {
    TestBed.configureTestingModule({
      imports: [HostComponent, MatIconTestingModule],
      providers: [provideTransloco({ config: { availableLangs: ['en_US'], defaultLang: 'en_US' } })],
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
      providers: [provideTransloco({ config: { availableLangs: ['en_US'], defaultLang: 'en_US' } })],
    })
    const dialog = TestBed.inject(MatDialog)
    dialog.open(HostComponent)

    await vi.waitFor(() => {
      const container = document.querySelector('mat-dialog-container')
      expect(document.getElementById(container.getAttribute('aria-labelledby'))?.textContent.trim()).toBe('Edit')
    })
    dialog.closeAll()
  })
})
