import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import type { AgentSource } from '@seed/api'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { AgentMessageComponent } from './agent-message.component'

const sources: AgentSource[] = [
  { n: 1, kind: 'property', title: 'Property', document_id: null, page: null, excerpt: 'Site EUI: 52' },
  { n: 2, kind: 'document', title: 'audit.pdf', document_id: 4, page: 3, excerpt: 'The boiler is original.' },
  { n: 3, kind: 'reference', title: 'NYS TRM v13', document_id: null, page: 12, excerpt: 'Savings of a high-efficiency boiler.' },
  { n: 4, kind: 'reference', title: 'BuildingSync EEM: Install advanced metering systems', document_id: null, page: null, excerpt: 'Advanced metering.' },
]

describe('AgentMessageComponent sources', () => {
  let fixture: ComponentFixture<AgentMessageComponent>
  let component: AgentMessageComponent

  const element = () => fixture.nativeElement as HTMLElement
  const header = (n: number) => element().querySelector<HTMLElement>(`[data-source="${n}"]`)
  const headerText = (n: number) => header(n).textContent.replace(/\s+/g, ' ').trim()

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [
        AgentMessageComponent,
        getTranslocoTestingModule({ 'Page {{page}}': 'Page {{page}}', 'Show source {{n}}': 'Show source {{n}}', Reference: 'Reference' }),
      ],
    }).compileComponents()

    fixture = TestBed.createComponent(AgentMessageComponent)
    component = fixture.componentInstance
    fixture.componentRef.setInput('role', 'assistant')
    fixture.componentRef.setInput('text', 'The EUI is 52 [1]. The boiler is old [2], and a new one saves energy [3][4].')
    fixture.componentRef.setInput('sources', sources)
    fixture.detectChanges()
  })

  it('names the property record, and gives a document its page', () => {
    expect(headerText(1)).toContain('Property record')
    expect(headerText(2)).toContain('audit.pdf')
    expect(headerText(2)).toContain('Page 3')
  })

  it('labels the reference library as a reference, apart from the property record', () => {
    expect(headerText(3)).toContain('NYS TRM v13')
    expect(headerText(3)).toContain('Reference')
    expect(headerText(3)).toContain('Page 12')
    expect(headerText(4)).toContain('BuildingSync EEM: Install advanced metering systems')
    expect(headerText(4)).toContain('Reference')
    expect(headerText(4)).not.toContain('Page')
    expect(headerText(1)).not.toContain('Reference')
    expect(headerText(2)).not.toContain('Reference')
  })

  it("opens a reference's excerpt from its citation", () => {
    const citation = [...element().querySelectorAll<HTMLButtonElement>('button[aria-label]')].find((button) => button.textContent.trim() === '[3]')
    expect(component.isExpanded(3)).toBeFalse()

    citation.click()
    fixture.detectChanges()

    expect(component.isExpanded(3)).toBeTrue()
    expect(header(3).getAttribute('aria-expanded')).toBe('true')
    expect(element().textContent).toContain('Savings of a high-efficiency boiler.')
  })

  it('shows the excerpt as text, not HTML', () => {
    fixture.componentRef.setInput('sources', [{ ...sources[2], excerpt: '<img src=x onerror=alert(1)>' }])
    fixture.detectChanges()

    expect(element().querySelector('img')).toBeNull()
    expect(element().textContent).toContain('<img src=x onerror=alert(1)>')
  })
})
