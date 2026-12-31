import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import type { AgentMapQuestion, AgentQuestionCounts, AgentQuestionMap } from '@seed/api'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { AgentQuestionFlowComponent } from './agent-question-flow.component'

const question = (id: string, overrides: Partial<AgentMapQuestion> = {}): AgentMapQuestion => ({
  id,
  text: `Question ${id}?`,
  intent: 'filter',
  support: 'supported',
  interest: 'medium',
  state: 'available',
  requires: [],
  missing: [],
  notes: '',
  leads_to: [],
  ...overrides,
})
const leads = (...ids: string[]) => ids.map((id) => ({ id, text: `Question ${id}?`, why: `Why ${id}` }))
const counts = (available: number, needs_data = 0, planned = 0): AgentQuestionCounts => ({
  questions: available + needs_data + planned,
  available,
  needs_data,
  planned,
})

const QUESTION_MAP: AgentQuestionMap = {
  data: [],
  scopes: [
    {
      agent: 'inventory',
      counts: counts(3, 2, 1),
      topics: [
        {
          id: 'size',
          title: 'Sizes',
          summary: '',
          counts: counts(2, 0, 1),
          questions: [
            question('s1', { leads_to: leads('s2', 'e1') }),
            question('s2', { leads_to: leads('e2') }),
            question('s3', { state: 'planned', support: 'planned' }),
          ],
        },
        {
          id: 'energy',
          title: 'Energy use',
          summary: '',
          counts: counts(1, 2),
          questions: [
            question('e1', { leads_to: leads('s1') }),
            question('e2', { state: 'needs_data', missing: ['meters'] }),
            question('e3', { state: 'needs_data', missing: ['meters', 'column:site_eui'] }),
          ],
        },
        { id: 'alone', title: 'Alone', summary: '', counts: counts(1), questions: [question('a1')] },
      ],
    },
    {
      agent: 'property',
      counts: counts(1),
      topics: [
        { id: 'files', title: 'Files', summary: '', counts: counts(1), questions: [question('f1', { text: 'How old is the roof?' })] },
      ],
    },
  ],
}

describe('AgentQuestionFlowComponent', () => {
  let fixture: ComponentFixture<AgentQuestionFlowComponent>

  const element = () => fixture.nativeElement as HTMLElement
  const text = () => element().textContent.replace(/\s+/g, ' ')
  const diagrams = () => [...element().querySelectorAll<SVGElement>('svg[role="img"]')]
  // What each box says it is, in the order drawn: its tooltip, which says what the lines of text of the box shorten
  const boxes = (svg: SVGElement) => [...svg.querySelectorAll('g > title')].map((title) => title.textContent.replace(/\s+/g, ' ').trim())
  const box = (svg: SVGElement, start: string) =>
    [...svg.querySelectorAll('g')].find((item) => item.querySelector('title').textContent.trim().startsWith(start))

  const create = (questionMap = QUESTION_MAP) => {
    fixture = TestBed.createComponent(AgentQuestionFlowComponent)
    fixture.componentRef.setInput('questionMap', questionMap)
    fixture.detectChanges()
  }

  beforeEach(async () => {
    await TestBed.configureTestingModule({ imports: [AgentQuestionFlowComponent, getTranslocoTestingModule()] }).compileComponents()
  })

  it('draws the topics of the portfolio with how many of their questions the data supports, and the arrows between them', () => {
    create()
    const [topics] = diagrams()

    expect(boxes(topics)).toHaveLength(3)
    expect(boxes(topics)).toEqual(
      expect.arrayContaining([
        'Sizes: 2 of 3 supported by your data',
        'Energy use: 1 of 3 supported by your data',
        'Alone: 1 of 1 supported by your data',
      ]),
    )
    // The arrows between the topics, with how many questions lead on, and not one for the topic alone
    expect([...topics.querySelectorAll('path[marker-end]')]).toHaveLength(2)
    expect([...topics.querySelectorAll('text')].map((label) => label.textContent.trim()).filter((label) => /^\d+$/.test(label))).toEqual([
      '2',
      '1',
    ])
    expect(topics.getAttribute('aria-label')).toBe('Diagram of how the topics lead on to each other')
  })

  it('shows how the busiest question of the busiest topic follows from others, and leads on, with why', () => {
    create()

    expect(text()).toContain('Follow a question')
    const steps = diagrams()[1]
    expect(boxes(steps)).toHaveLength(4)
    // The question, the one that leads to it, and the two it leads on to, of which one is of the other topic and also leads to it
    expect(boxes(steps)).toEqual(['Energy use: Question e1?', 'Question s1?', 'Question s2?', 'Energy use: Question e1?'])
    expect([...steps.querySelectorAll('path[marker-end] title')].map((why) => why.textContent)).toEqual(['Why s1', 'Why s2', 'Why e1'])
    // The boxes of the other topic are dashed, and the question is outlined
    expect([...steps.querySelectorAll('rect[stroke-dasharray]')]).toHaveLength(2)
    expect([...steps.querySelectorAll('rect[stroke-width="3"]')]).toHaveLength(1)
    expect(text()).toContain('Why s1')
  })

  it('follows a question when its box is clicked, even into another topic, and shows the topic that is clicked', () => {
    create()

    box(diagrams()[1], 'Question s2').dispatchEvent(new Event('click'))
    fixture.detectChanges()
    expect(fixture.componentInstance.questionId()).toBe('s2')
    expect(boxes(diagrams()[1])).toEqual(['Question s1?', 'Question s2?', 'Energy use: Question e2?'])

    box(diagrams()[1], 'Energy use').dispatchEvent(new Event('click'))
    fixture.detectChanges()
    expect(fixture.componentInstance.topicId()).toBe('energy')
    expect(fixture.componentInstance.questionId()).toBe('e2')
    box(diagrams()[0], 'Sizes').dispatchEvent(new Event('click'))
    fixture.detectChanges()
    expect(fixture.componentInstance.topicId()).toBe('size')
    expect(fixture.componentInstance.questionId()).toBe('s1')
  })

  it('has nothing to follow for a topic whose questions lead nowhere and that nothing leads to', () => {
    create()

    fixture.componentInstance.chooseTopic('alone')
    fixture.detectChanges()

    expect(text()).toContain('No question of this topic leads on to another, or is led to, yet.')
    expect(diagrams()).toHaveLength(1)
  })

  it('shows the questions about one building in diagrams of their own', () => {
    create()
    fixture.componentInstance.scopeName.set('property')
    fixture.detectChanges()

    expect(boxes(diagrams()[0])).toEqual(['Files: 1 of 1 supported by your data'])
    expect(text()).toContain('No question of this topic leads on to another, or is led to, yet.')
    expect(text()).not.toContain('Sizes')
  })

  it('says which kinds of data the questions that are built need, and how many each would unlock', () => {
    create()

    expect(text()).toContain('What to add to unlock more questions')
    expect(text()).toContain('Meter readings 2 need it · 1 would be unlocked by it alone')
    expect(text()).toContain('Column site_eui 1 need it')
    expect(text()).not.toContain('Column site_eui 1 need it · ')
  })

  it('says when the data supports every question that is built', () => {
    create()
    fixture.componentInstance.scopeName.set('property')
    fixture.detectChanges()

    expect(text()).toContain('Your data supports every question that is built.')
  })
})
