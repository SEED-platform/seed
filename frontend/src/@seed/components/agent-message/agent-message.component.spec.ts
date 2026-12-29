import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import type { MockInstance } from 'vitest'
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
        getTranslocoTestingModule({
          'Page {{page}}': 'Page {{page}}',
          'Show source {{n}}': 'Show source {{n}}',
          'Not a source: the agent was given no source {{n}}': 'Not a source: the agent was given no source {{n}}',
          Reference: 'Reference',
        }),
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
    expect(component.isExpanded(3)).toBe(false)

    citation.click()
    fixture.detectChanges()

    expect(component.isExpanded(3)).toBe(true)
    expect(header(3).getAttribute('aria-expanded')).toBe('true')
    expect(element().textContent).toContain('Savings of a high-efficiency boiler.')
  })

  it('marks a citation of a source it was not given, which the model made up', () => {
    fixture.componentRef.setInput('sources', sources.slice(0, 1))
    fixture.detectChanges()

    const cited = [...element().querySelectorAll('button[aria-label], span[tabindex]')].map((item) => [item.tagName, item.textContent.trim()])
    expect(cited).toEqual([
      ['BUTTON', '[1]'],
      ['SPAN', '[2] (Not a source: the agent was given no source 2)'],
      ['SPAN', '[3] (Not a source: the agent was given no source 3)'],
      ['SPAN', '[4] (Not a source: the agent was given no source 4)'],
    ])
  })

  it('leaves the numbers of an answer without sources as text', () => {
    fixture.componentRef.setInput('sources', [])
    fixture.detectChanges()

    expect(element().querySelectorAll('button[aria-label], span[tabindex]')).toHaveLength(0)
    expect(element().textContent).toContain('[2]')
  })

  it('shows the excerpt as text, not HTML', () => {
    fixture.componentRef.setInput('sources', [{ ...sources[2], excerpt: '<img src=x onerror=alert(1)>' }])
    fixture.detectChanges()

    expect(element().querySelector('img')).toBeNull()
    expect(element().textContent).toContain('<img src=x onerror=alert(1)>')
  })
})

describe('AgentMessageComponent tables', () => {
  const TABLE = '| Measure | Cost |\n| --- | --- |\n| LED retrofit | $1,000 |\n| Boiler | $5,000 [2] |'
  let fixture: ComponentFixture<AgentMessageComponent>
  let click: MockInstance<HTMLAnchorElement['click']>

  const buttons = () => [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')].filter((item) => item.textContent.trim() === 'Download as CSV')
  const saved = async () => {
    const [blob] = vi.mocked(URL.createObjectURL).mock.lastCall as [Blob]
    return { name: (click.mock.contexts.at(-1) as HTMLAnchorElement).download, content: await blob.text() }
  }

  beforeEach(async () => {
    click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined)
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:test')
    vi.spyOn(URL, 'revokeObjectURL').mockReturnValue(undefined)
    await TestBed.configureTestingModule({ imports: [AgentMessageComponent, getTranslocoTestingModule()] }).compileComponents()

    fixture = TestBed.createComponent(AgentMessageComponent)
    fixture.componentRef.setInput('role', 'assistant')
    fixture.componentRef.setInput('text', TABLE)
    fixture.componentRef.setInput('subject', 'Main Street Tower')
    fixture.componentRef.setInput('question', 'What measures are recommended?')
    fixture.detectChanges()
  })

  it('saves a table as a CSV file, named for the property and what its columns are', async () => {
    buttons()[0].click()

    expect(await saved()).toEqual({
      name: 'main-street-tower-measure-cost-table.csv',
      content: ['"Measure","Cost"', '"LED retrofit","$1,000"', '"Boiler","$5,000 [2]"'].join('\n'),
    })
  })

  it('numbers the files when an answer has several tables', async () => {
    fixture.componentRef.setInput('text', `${TABLE}\n\nAnd then:\n\n| Year | Cost |\n| --- | --- |\n| 2030 | $1 |`)
    fixture.detectChanges()

    expect(buttons()).toHaveLength(2)
    buttons()[1].click()

    expect((await saved()).name).toBe('main-street-tower-year-cost-table-2.csv')
  })

  it('names the file for the question when the table has no column names', async () => {
    fixture.componentRef.setInput('text', '| | |\n| --- | --- |\n| LED | $1 |')
    fixture.detectChanges()

    buttons()[0].click()

    expect((await saved()).name).toBe('main-street-tower-what-measures-are-recommended-table.csv')
  })

  it('does not offer a table that is still being written', () => {
    fixture.componentRef.setInput('complete', false)
    fixture.detectChanges()

    expect(buttons()).toHaveLength(0)
    expect((fixture.nativeElement as HTMLElement).querySelector('table')).not.toBeNull()
  })
})
