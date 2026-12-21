import { TestBed } from '@angular/core/testing'
import { of } from 'rxjs'
import type { PropertyElement } from '@seed/api'
import { PropertyElementService, UniformatService } from '@seed/api'
import { ConfigService } from '@seed/services'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { BuildingElementsGridComponent } from './building-elements-grid.component'

describe('BuildingElementsGridComponent', () => {
  const setup = async (elements: PropertyElement[]) => {
    await TestBed.configureTestingModule({
      imports: [BuildingElementsGridComponent, getTranslocoTestingModule()],
      providers: [
        { provide: ConfigService, useValue: { gridTheme$: of({ withParams: () => null }) } },
        { provide: PropertyElementService, useValue: { getElements: () => of(elements) } },
        { provide: UniformatService, useValue: { getUniformat: () => of({}) } },
      ],
    }).compileComponents()

    const fixture = TestBed.createComponent(BuildingElementsGridComponent)
    fixture.componentRef.setInput('orgId', 1)
    fixture.componentRef.setInput('propertyId', 2)
    fixture.componentInstance.loadData()
    fixture.detectChanges()
    return fixture.nativeElement as HTMLElement
  }

  it('says there are no property elements instead of showing an empty table', async () => {
    const element = await setup([])

    expect(element.textContent).toContain('No property elements.')
    expect(element.querySelector('ag-grid-angular')).toBeNull()
  })

  it('shows the table, not the empty message, when there are elements', async () => {
    const element = await setup([{ id: 1, code: 'B2010', description: 'Exterior walls' } as unknown as PropertyElement])

    expect(element.textContent).not.toContain('No property elements.')
    expect(element.querySelector('ag-grid-angular')).not.toBeNull()
  })
})
