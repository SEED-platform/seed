import { TestBed } from '@angular/core/testing'
import { of } from 'rxjs'
import type { Scenario } from '@seed/api'
import { ScenarioService } from '@seed/api'
import { ConfigService } from '@seed/services'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { ScenariosGridComponent } from './scenarios-grid.component'

describe('ScenariosGridComponent', () => {
  const setup = async (scenarios: Scenario[] | undefined) => {
    await TestBed.configureTestingModule({
      imports: [ScenariosGridComponent, getTranslocoTestingModule({ 'Scenarios & Measures': 'Scenarios & Measures' })],
      providers: [
        { provide: ConfigService, useValue: { gridTheme$: of(null) } },
        { provide: ScenarioService, useValue: {} },
      ],
    }).compileComponents()

    const fixture = TestBed.createComponent(ScenariosGridComponent)
    fixture.componentRef.setInput('view', { date_edited: 1700000000000, history: [], state: { scenarios } })
    fixture.componentInstance.initScenarios()
    fixture.detectChanges()
    return fixture.nativeElement as HTMLElement
  }

  it('keeps the section header and says so when there are no scenarios or measures', async () => {
    const element = await setup(undefined)

    expect(element.textContent).toContain('Scenarios & Measures')
    expect(element.textContent).toContain('No scenarios or measures.')
  })

  it('shows the scenarios, not the empty message, when there are some', async () => {
    const element = await setup([{ id: 1, name: 'Lighting retrofit', measures: [] } as unknown as Scenario])

    expect(element.textContent).toContain('Scenarios & Measures')
    expect(element.textContent).toContain('Lighting retrofit')
    expect(element.textContent).not.toContain('No scenarios or measures.')
  })
})
