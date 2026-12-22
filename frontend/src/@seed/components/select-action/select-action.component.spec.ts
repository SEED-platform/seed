import { ChangeDetectionStrategy, Component, viewChild } from '@angular/core'
import { TestBed } from '@angular/core/testing'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { MaterialImports } from '@seed/materials'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { SelectActionComponent } from './select-action.component'

@Component({
  template: `
    <span id="actions">Actions</span>
    <seed-select-action [menu]="menu" labelId="actions"></seed-select-action>
    <mat-menu #menu="matMenu"><button mat-menu-item>Export</button></mat-menu>
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [MaterialImports, SelectActionComponent],
})
class HostComponent {
  readonly selectAction = viewChild(SelectActionComponent)
}

describe('SelectActionComponent', () => {
  it('is named by its label and value, opens the menu, and takes focus', async () => {
    await TestBed.configureTestingModule({
      imports: [HostComponent, MatIconTestingModule, getTranslocoTestingModule({})],
    }).compileComponents()
    const fixture = TestBed.createComponent(HostComponent)
    fixture.detectChanges()
    await fixture.whenStable()
    fixture.detectChanges()

    const element = fixture.nativeElement as HTMLElement
    const trigger = element.querySelector('button')
    const names = trigger.getAttribute('aria-labelledby').split(' ')
    expect(names.map((id) => element.querySelector(`#${id}`).textContent.trim())).toEqual(['Actions', 'Select Action'])

    document.body.append(element)
    fixture.componentInstance.selectAction().focus()
    expect(document.activeElement).toBe(trigger)

    trigger.click()
    fixture.detectChanges()
    expect(document.querySelector('[mat-menu-item]').textContent).toContain('Export')
    element.remove()
  })
})
