import { Component } from '@angular/core'
import { TestBed } from '@angular/core/testing'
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
  close = jasmine.createSpy('close')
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

    button.focus()
    const header = fixture.debugElement.query((de) => de.componentInstance instanceof ModalHeaderComponent)
      .componentInstance as ModalHeaderComponent
    header.moveInitialFocusPastClose()

    expect(document.activeElement).toBe(host.querySelector('#first-field'))
    fixture.destroy()
  })
})
