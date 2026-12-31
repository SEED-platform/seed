import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { of, throwError } from 'rxjs'
import type { MockedObject } from 'vitest'
import type { AgentMapQuestion, AgentQuestionMap } from '@seed/api'
import { AgentService } from '@seed/api'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { AgentQuestionMapComponent } from './agent-question-map.component'

const question = (overrides: Partial<AgentMapQuestion>): AgentMapQuestion => ({
  id: 'inv.sizes.large',
  text: 'Which buildings are larger than 100,000 sqft?',
  intent: 'filter',
  support: 'supported',
  interest: 'high',
  state: 'available',
  requires: [],
  missing: [],
  notes: '',
  leads_to: [],
  ...overrides,
})

const QUESTION_MAP: AgentQuestionMap = {
  data: [
    { fact: 'meters', has: false },
    { fact: 'labels', has: true },
  ],
  scopes: [
    {
      agent: 'inventory',
      counts: { questions: 3, available: 1, needs_data: 1, planned: 1 },
      topics: [
        {
          id: 'sizes',
          title: 'Sizes',
          summary: 'How big the buildings are',
          counts: { questions: 2, available: 1, needs_data: 1, planned: 0 },
          questions: [
            question({
              requires: ['column:gross_floor_area'],
              leads_to: [{ id: 'inv.energy.summer', text: 'Which buildings use a lot in summer?', why: 'Size explains use' }],
            }),
            question({
              id: 'inv.sizes.summer',
              text: 'Which large buildings use a lot in summer?',
              state: 'needs_data',
              requires: ['meters', 'column:site_eui', 'extra:campus'],
              missing: ['meters', 'column:site_eui', 'extra:campus'],
            }),
          ],
        },
        {
          id: 'energy',
          title: 'Energy',
          summary: '',
          counts: { questions: 1, available: 0, needs_data: 0, planned: 1 },
          questions: [
            question({
              id: 'inv.energy.hourly',
              text: 'Which buildings peak at night?',
              state: 'planned',
              support: 'planned',
              notes: 'Needs hourly data',
            }),
          ],
        },
      ],
    },
    {
      agent: 'property',
      counts: { questions: 1, available: 1, needs_data: 0, planned: 0 },
      topics: [
        {
          id: 'files',
          title: 'Files',
          summary: '',
          counts: { questions: 1, available: 1, needs_data: 0, planned: 0 },
          questions: [
            question({
              id: 'prop.files.roof',
              text: 'How old is the roof?',
              intent: 'record',
              support: 'partial',
              notes: 'Only from documents',
            }),
          ],
        },
      ],
    },
  ],
}

describe('AgentQuestionMapComponent', () => {
  let fixture: ComponentFixture<AgentQuestionMapComponent>
  let agentService: MockedObject<AgentService>

  const element = () => fixture.nativeElement as HTMLElement
  const text = () => element().textContent.replace(/\s+/g, ' ')
  const search = (words: string) => {
    const input = element().querySelector<HTMLInputElement>('input[type="search"]')
    input.value = words
    input.dispatchEvent(new Event('input'))
    fixture.detectChanges()
  }
  const tab = (name: string) => [...element().querySelectorAll<HTMLElement>('[role="tab"]')].find((item) => item.textContent.includes(name))
  const open = () => {
    for (const header of element().querySelectorAll<HTMLElement>('mat-expansion-panel-header')) header.click()
    fixture.detectChanges()
  }

  beforeEach(async () => {
    agentService = { getQuestionMap: vi.fn().mockName('AgentService.getQuestionMap') } as unknown as MockedObject<AgentService>
    agentService.getQuestionMap.mockReturnValue(of(QUESTION_MAP))
    await TestBed.configureTestingModule({
      imports: [AgentQuestionMapComponent, getTranslocoTestingModule()],
      providers: [{ provide: AgentService, useValue: agentService }],
    }).compileComponents()

    fixture = TestBed.createComponent(AgentQuestionMapComponent)
    fixture.componentRef.setInput('orgId', 7)
    fixture.detectChanges()
  })

  it("fetches the organization's map and says what the data has", () => {
    expect(agentService.getQuestionMap).toHaveBeenCalledExactlyOnceWith(7)
    expect(text()).toContain('Meter readings: No')
    expect(text()).toContain('Labels: Yes')
  })

  it('has the questions about the portfolio and those about one building in tabs of their own, with their counts', () => {
    expect(tab('Portfolio questions (3)')).toBeTruthy()
    expect(tab('Building questions (1)')).toBeTruthy()
    expect(text()).toContain('1 of 3 supported by your data')
    expect(text()).toContain('1 need more data')
    expect(text()).toContain('1 not built yet')
    expect(text()).toContain('Sizes')
    expect(text()).toContain('Energy')
    expect(text()).not.toContain('Files')
  })

  it("shows a topic's questions with whether the data supports each, and what is missing", () => {
    open()

    expect(text()).toContain('How big the buildings are')
    expect(text()).toContain('Which buildings are larger than 100,000 sqft?')
    expect(text()).toContain('Available')
    expect(text()).toContain('Needs more data')
    expect(text()).toContain('Needs Meter readings')
    expect(text()).toContain('Needs Column site_eui')
    expect(text()).toContain('Needs Extra data column campus')
    expect(text()).toContain('Not built yet')
    expect(text()).toContain('Needs hourly data')
  })

  it('shows what a question leads on to, and why', () => {
    open()

    expect(text()).toContain('Leads on to (1)')
    expect(text()).toContain('Which buildings use a lot in summer? — Size explains use')
  })

  it('shows the questions about one building in its own tab', () => {
    tab('Building questions').click()
    fixture.detectChanges()
    open()

    expect(text()).toContain('How old is the roof?')
    expect(text()).toContain('Partly supported')
    expect(text()).toContain('Only from documents')
    expect(text()).not.toContain('Which buildings are larger than 100,000 sqft?')
  })

  it('narrows the questions to those that have the words searched for, with their topics open', () => {
    search('summer')

    expect(text()).toContain('Which large buildings use a lot in summer?')
    expect(text()).not.toContain('Which buildings peak at night?')
    expect(text()).not.toContain('Energy')

    search('zzz')
    expect(text()).toContain('No question matches.')
  })

  it('can show only the questions the data supports', () => {
    open()
    element().querySelector<HTMLInputElement>('mat-checkbox input').click()
    fixture.detectChanges()
    open()

    expect(text()).toContain('Which buildings are larger than 100,000 sqft?')
    expect(text()).not.toContain('Which large buildings use a lot in summer?')
    expect(text()).not.toContain('Which buildings peak at night?')
  })

  it('says when the questions cannot be loaded, and tries again', () => {
    agentService.getQuestionMap.mockReturnValue(throwError(() => new Error('Forbidden')))
    fixture = TestBed.createComponent(AgentQuestionMapComponent)
    fixture.componentRef.setInput('orgId', 7)
    fixture.detectChanges()
    expect(text()).toContain('The questions could not be loaded.')

    agentService.getQuestionMap.mockReturnValue(of(QUESTION_MAP))
    element().querySelector('button').click()
    fixture.detectChanges()

    expect(agentService.getQuestionMap).toHaveBeenCalledTimes(3)
    expect(text()).toContain('Portfolio questions (3)')
  })

  it("fetches the next organization's map when the organization changes", () => {
    fixture.componentRef.setInput('orgId', 8)
    fixture.detectChanges()

    expect(agentService.getQuestionMap).toHaveBeenLastCalledWith(8)
  })

  it('can show diagrams of how the questions lead on instead of the list, and the list again', () => {
    const toggle = (label: string) =>
      [...element().querySelectorAll<HTMLElement>('mat-button-toggle button')].find((item) => item.textContent.trim() === label)
    expect(element().querySelector('seed-agent-question-flow')).toBeNull()

    toggle('Diagrams').click()
    fixture.detectChanges()
    expect(element().querySelector('seed-agent-question-flow')).not.toBeNull()
    expect(text()).toContain('How the topics lead on to each other')
    expect(element().querySelector('input[type="search"]')).toBeNull()

    toggle('List').click()
    fixture.detectChanges()
    expect(element().querySelector('seed-agent-question-flow')).toBeNull()
    expect(text()).toContain('Portfolio questions (3)')
  })
})
