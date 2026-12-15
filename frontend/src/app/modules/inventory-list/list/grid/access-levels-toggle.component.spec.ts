import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { AccessLevelsToggleComponent } from './access-levels-toggle.component'

describe('AccessLevelsToggleComponent', () => {
  let fixture: ComponentFixture<AccessLevelsToggleComponent>
  let toggled: number

  const buttons = () => [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')]

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [AccessLevelsToggleComponent, MatIconTestingModule, getTranslocoTestingModule()],
    }).compileComponents()

    fixture = TestBed.createComponent(AccessLevelsToggleComponent)
    fixture.componentRef.setInput('names', ['Campus', 'Building'])
    toggled = 0
    fixture.componentInstance.toggled.subscribe(() => toggled++)
    fixture.detectChanges()
  })

  it('offers to hide the columns that are shown', () => {
    expect(buttons().map((button) => button.textContent.trim())).toEqual(['Hide Access Levels'])

    buttons()[0].click()
    expect(toggled).toBe(1)
  })

  // The count tells the user how many columns there are to see
  it('offers to show the hidden columns, and how many levels there are', () => {
    fixture.componentRef.setInput('shown', false)
    fixture.detectChanges()

    expect(buttons().map((button) => button.textContent.replace(/\s+/g, ' ').trim())).toEqual(['Show Access Levels 2'])

    buttons()[0].click()
    expect(toggled).toBe(1)
  })

  it('keeps the keyboard focus, so that it can be toggled again', () => {
    const [button] = buttons()
    button.focus()

    for (const shown of [false, true]) {
      fixture.componentRef.setInput('shown', shown)
      fixture.detectChanges()
      expect(document.activeElement).toBe(button)
    }
  })
})
