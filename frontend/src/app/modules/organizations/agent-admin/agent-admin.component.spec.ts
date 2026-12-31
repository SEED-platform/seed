import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import type { MatDialogRef } from '@angular/material/dialog'
import { MatDialog } from '@angular/material/dialog'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { provideNoopAnimations } from '@angular/platform-browser/animations'
import { provideRouter } from '@angular/router'
import { NEVER, of, Subject, throwError } from 'rxjs'
import type { MockedObject } from 'vitest'
import type { AgentAdminOrganization, AgentAdminUsage, AgentTokenSpent, AgentTokenUsage } from '@seed/api'
import { AgentService } from '@seed/api'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { AgentAdminComponent } from './agent-admin.component'

const organization = (id: number, name: string, tokens: number): AgentAdminOrganization => ({
  id,
  name,
  parent_org_id: null,
  agent_enabled: id !== 2,
  agent_admin_disabled: false,
  monthly_token_budget: id === 3 ? 100_000 : null,
  spent_this_month: id === 3 ? 85_000 : 0,
  knowledge: { sources: 1, contexts: 40, tokens: tokens - 1000, embedded_contexts: 40 },
  documents: { documents: 2, contexts: 10, tokens: 1000, embedded_contexts: 0 },
  contexts: 50,
  tokens,
})

const usage: AgentAdminUsage = {
  organizations: [organization(1, 'Small', 2000), organization(2, 'Large', 1_234_567), organization(3, 'Medium', 50_000)],
  totals: { organizations: 3, sources: 3, documents: 6, contexts: 150, tokens: 1_286_567, embedded_contexts: 120 },
  embedding_model: 'embedding-model',
}

const spent = (overrides: Partial<AgentTokenSpent> = {}): AgentTokenSpent => ({
  requests: 0,
  prompt_tokens: 0,
  completion_tokens: 0,
  embedding_tokens: 0,
  total_tokens: 0,
  estimated_requests: 0,
  last_used: null,
  ...overrides,
})

const tokenUsage: AgentTokenUsage = {
  period: { days: 30, since: '2026-04-01T00:00:00Z' },
  totals: spent({
    requests: 12,
    prompt_tokens: 1_000_000,
    completion_tokens: 200_000,
    embedding_tokens: 34_567,
    total_tokens: 1_234_567,
    estimated_requests: 2,
  }),
  organizations: [
    {
      id: 7,
      name: 'Busy',
      parent_org_id: null,
      agent_enabled: true,
      users: 2,
      ...spent({
        requests: 12,
        prompt_tokens: 1_000_000,
        completion_tokens: 200_000,
        embedding_tokens: 34_567,
        total_tokens: 1_234_567,
        estimated_requests: 2,
        last_used: '2026-04-20T12:30:00Z',
      }),
    },
    { id: 8, name: 'Quiet', parent_org_id: null, agent_enabled: false, users: 0, ...spent() },
  ],
  users: [
    {
      organization_id: 7,
      organization_name: 'Busy',
      user_id: 5,
      email: 'ada@example.com',
      name: 'Ada Lovelace',
      ...spent({ requests: 6, total_tokens: 900_000 }),
    },
    {
      organization_id: 7,
      organization_name: 'Busy',
      user_id: 6,
      email: 'grace@example.com',
      name: null,
      ...spent({ requests: 4, total_tokens: 300_000 }),
    },
    {
      organization_id: 7,
      organization_name: 'Busy',
      user_id: null,
      email: null,
      name: null,
      ...spent({ requests: 2, total_tokens: 34_567, estimated_requests: 2 }),
    },
  ],
  features: [
    { feature: 'property_question', label: 'Property questions', ...spent({ requests: 10, total_tokens: 1_200_000 }) },
    { feature: 'indexing', label: 'Reading documents', ...spent({ requests: 2, total_tokens: 34_567, estimated_requests: 2 }) },
  ],
}

describe('AgentAdminComponent', () => {
  let fixture: ComponentFixture<AgentAdminComponent>
  let component: AgentAdminComponent
  let agentService: MockedObject<AgentService>

  const element = () => fixture.nativeElement as HTMLElement
  const rowNames = () => [...element().querySelectorAll('tr[mat-row] td:first-child')].map((cell) => cell.textContent.trim())
  const footer = () => element().querySelector('tr[mat-footer-row]').textContent.replace(/\s+/g, ' ')
  const header = (label: string) => [...element().querySelectorAll<HTMLElement>('th')].find((cell) => cell.textContent.includes(label))
  const sortBy = (label: string) => {
    header(label).click()
    fixture.detectChanges()
  }

  const create = () => {
    fixture = TestBed.createComponent(AgentAdminComponent)
    component = fixture.componentInstance
    fixture.detectChanges()
  }

  beforeEach(async () => {
    agentService = {
      getAdminUsage: vi.fn().mockName('AgentService.getAdminUsage'),
      getTokenUsage: vi.fn().mockName('AgentService.getTokenUsage'),
      getAdminConfig: vi.fn().mockName('AgentService.getAdminConfig'),
      setBudget: vi.fn().mockName('AgentService.setBudget'),
    } as unknown as MockedObject<AgentService>
    // The server panel's specs are its own
    agentService.getAdminConfig.mockReturnValue(NEVER)
    agentService.getAdminUsage.mockReturnValue(of(usage))
    // The size table's specs don't need the tokens, which stay loading
    agentService.getTokenUsage.mockReturnValue(NEVER)
    await TestBed.configureTestingModule({
      imports: [
        AgentAdminComponent,
        MatIconTestingModule,
        getTranslocoTestingModule({
          'Total ({{count}} organizations)': 'Total ({{count}} organizations)',
          '{{spent}} of {{budget}}': '{{spent}} of {{budget}}',
          'Showing {{shown}} of {{total}} users': 'Showing {{shown}} of {{total}} users',
          '{{estimated}} of {{requests}} requests were estimated from text length because the model server did not report tokens':
            '{{estimated}} of {{requests}} requests were estimated from text length because the model server did not report tokens',
        }),
      ],
      providers: [
        // eslint-disable-next-line @typescript-eslint/no-deprecated -- seed-alert still uses @angular/animations
        provideNoopAnimations(),
        provideRouter([]),
        { provide: AgentService, useValue: agentService },
      ],
    }).compileComponents()
  })

  it('lists the organizations by tokens, largest first, with numbers separated by thousands', () => {
    create()

    expect(rowNames()).toEqual(['Large', 'Medium', 'Small'])
    expect(element().textContent).toContain('1,234,567')
    expect(element().textContent).toContain('embedding-model')
  })

  it("shows each organization's tokens this month against its budget, and sets a budget", () => {
    create()
    expect(element().textContent).toContain('85,000 of 100,000')
    expect(element().textContent).toContain('no limit')

    agentService.setBudget.mockReturnValue(of({}))
    agentService.getAdminUsage.mockClear()
    const open = vi.spyOn(MatDialog.prototype, 'open').mockReturnValue({ afterClosed: () => of(250_000) } as MatDialogRef<unknown>)
    component.editBudget(component.rows()[1])

    expect(open).toHaveBeenCalled()
    expect(agentService.setBudget).toHaveBeenCalledExactlyOnceWith({ organizationId: 3, budget: 250_000 })
  })

  it("shows the month's dollars of all organizations against the server's limit, and warns near it and at it", () => {
    const show = (spent: number, warning: boolean, exhausted: boolean) => {
      agentService.getAdminUsage.mockReturnValue(of({ ...usage, server_budget: { budget: 90, spent, share: spent / 90, warning, exhausted } }))
      create()
      return element().textContent
    }

    const under = show(12.345, false, false)
    expect(under).toContain('$12.35 of $90.00')
    expect(under).not.toContain('Most of the budget is spent.')
    expect(show(75, true, false)).toContain('Most of the budget is spent.')
    const spent = show(90, true, true)
    expect(spent).toContain('The server limit is reached')
    expect(spent).not.toContain('Most of the budget is spent.')
  })

  it("doesn't mention a server limit when there is none", () => {
    agentService.getAdminUsage.mockReturnValue(of({ ...usage, server_budget: null }))
    create()
    expect(element().textContent).not.toContain('Spent this month, all organizations')
  })

  it('leaves the budget when the dialog is cancelled', () => {
    create()
    vi.spyOn(MatDialog.prototype, 'open').mockReturnValue({ afterClosed: () => of(undefined) } as MatDialogRef<unknown>)
    component.editBudget(component.rows()[0])
    expect(agentService.setBudget).not.toHaveBeenCalled()
  })

  it('shows the totals, with the library and the documents separately', () => {
    create()

    expect(footer()).toContain('Total (3 organizations)')
    expect(footer()).toContain('1,286,567')
    expect(footer()).toContain('80%')
    expect(component.totals()).toEqual(expect.objectContaining({ libraryTokens: 1_283_567, documentTokens: 3000, tokens: 1_286_567 }))
  })

  it('sorts by a column, which a second click reverses', () => {
    create()

    sortBy('Total tokens')
    expect(rowNames()).toEqual(['Small', 'Medium', 'Large'])

    sortBy('Organization')
    expect(rowNames()).toEqual(['Large', 'Medium', 'Small'])
    sortBy('Organization')
    expect(rowNames()).toEqual(['Small', 'Medium', 'Large'])
    expect(header('Organization').getAttribute('aria-sort')).toBe('descending')
  })

  it('says when the usage could not be loaded, and loads it again when asked', () => {
    agentService.getAdminUsage.mockReturnValue(throwError(() => new Error('Forbidden')))
    create()

    expect(element().textContent).toContain('The agent usage could not be loaded.')
    expect(element().querySelector('tr[mat-row]')).toBeNull()

    agentService.getAdminUsage.mockReturnValue(of(usage))
    const retry = [...element().querySelectorAll('button')].find((button) => button.textContent.trim() === 'Retry')
    retry.click()
    fixture.detectChanges()

    expect(rowNames()).toEqual(['Large', 'Medium', 'Small'])
    expect(element().textContent).not.toContain('could not be loaded')
  })

  it('says when there are no organizations', () => {
    agentService.getAdminUsage.mockReturnValue(of({ ...usage, organizations: [], embedding_model: null }))
    create()

    expect(element().textContent).toContain('No organizations found.')
    expect(element().textContent).toContain('None (keyword search only)')
  })

  describe('token usage', () => {
    const ESTIMATE = 'were estimated from text length because the model server did not report tokens'
    const section = () => element().querySelector('section[aria-labelledby="agent-token-usage-heading"]')
    const table = (name: 'organizations' | 'users' | 'features') =>
      element().querySelector(`table[aria-labelledby="agent-token-${name}-heading"]`)
    const rows = (name: 'organizations' | 'users' | 'features') => [...table(name).querySelectorAll('tr[mat-row]')]
    const text = (node: Element) => node.textContent.replace(/\s+/g, ' ').trim()
    const cells = (row: Element) => [...row.querySelectorAll('td')].map(text).join(' ')
    const marks = (name: 'organizations' | 'users' | 'features') => {
      return rows(name).map((row) => row.querySelector('[role="img"]')?.textContent.trim() ?? null)
    }
    const filter = (value: string) => {
      const input = section().querySelector('input')
      input.value = value
      input.dispatchEvent(new Event('input'))
      fixture.detectChanges()
    }
    const choose = async (label: string) => {
      element().querySelector<HTMLElement>('mat-select .mat-mdc-select-trigger').click()
      fixture.detectChanges()
      await fixture.whenStable()
      ;[...document.querySelectorAll<HTMLElement>('mat-option')].find((option) => option.textContent.includes(label)).click()
      fixture.detectChanges()
    }

    beforeEach(() => {
      agentService.getTokenUsage.mockReturnValue(of(tokenUsage))
    })

    it('shows the tokens in total, by organization, by user and by kind of request, an organization without use too', () => {
      create()

      expect(agentService.getTokenUsage).toHaveBeenCalledExactlyOnceWith(30)
      expect(text(section().querySelector('dl'))).toMatch(/Total tokens\s*≈ 1,234,567/)
      expect(rows('organizations').map(cells)).toEqual([
        expect.stringMatching(/^Busy 2 12 1,000,000 200,000 34,567 ≈ 1,234,567 2026-04-\d\d \d\d:\d\d$/),
        expect.stringMatching(/^Quiet\s*Agent: Off 0 0 0 0 0 0 —None$/),
      ])
      expect(rows('users').map((row) => [...row.querySelectorAll('td:nth-child(2) div')].map(text))).toEqual([
        ['Ada Lovelace', 'ada@example.com'],
        ['grace@example.com'],
        ['System (no user)', 'Work nobody started, or a deleted user'],
      ])
      expect(rows('features').map(cells)).toEqual(['Property questions 10 1,200,000', 'Reading documents 2 ≈ 34,567'])
    })

    it('marks only the estimated tokens with an approximation that says how many requests were estimated', () => {
      create()

      expect(marks('organizations')).toEqual(['≈', null])
      expect(marks('users')).toEqual([null, null, '≈'])
      expect(marks('features')).toEqual([null, '≈'])
      const estimated = rows('users')[2].querySelector('[role="img"]')
      expect(estimated.getAttribute('title')).toBe(`2 of 2 requests ${ESTIMATE}`)
      expect(estimated.getAttribute('aria-label')).toBe(`2 of 2 requests ${ESTIMATE}`)
      expect(rows('organizations')[0].querySelector('[role="img"]').getAttribute('aria-label')).toBe(`2 of 12 requests ${ESTIMATE}`)
      expect(section().textContent).toContain('≈ = some tokens are estimated')

      agentService.getTokenUsage.mockReturnValue(of({ ...tokenUsage, totals: { ...tokenUsage.totals, estimated_requests: 0 } }))
      component.loadTokens()
      fixture.detectChanges()
      expect(section().textContent).not.toContain('≈ = some tokens are estimated')
    })

    it('filters the users by organization, name or email', () => {
      create()
      expect(text(section())).toContain('Showing 3 of 3 users')

      filter('GRACE')
      expect(rows('users').length).toBe(1)
      expect(text(section())).toContain('Showing 1 of 3 users')

      filter('busy')
      expect(rows('users').length).toBe(3)

      filter('nobody@')
      expect(table('users')).toBeNull()
      expect(text(section())).toContain('No users match the filter.')
    })

    it('loads the tokens of another period, or of all time, when it changes', async () => {
      create()
      await fixture.whenStable()
      fixture.detectChanges()
      expect(element().querySelector('mat-select').textContent).toContain('Last 30 days')

      await choose('All time')
      expect(agentService.getTokenUsage).toHaveBeenCalledWith(null)

      await choose('Last 7 days')
      expect(agentService.getTokenUsage.mock.calls).toEqual([[30], [null], [7]])
    })

    it('ignores the slower answer for the period before', () => {
      const slow$ = new Subject<AgentTokenUsage>()
      agentService.getTokenUsage
        .mockReturnValueOnce(slow$)
        .mockReturnValueOnce(of({ ...tokenUsage, totals: spent(), organizations: [], users: [], features: [] }))
      create()

      component.onPeriodChange('all-time')
      fixture.detectChanges()
      expect(slow$.observed).toBe(false)

      slow$.next(tokenUsage)
      fixture.detectChanges()
      expect(component.tokenUsage().totals.requests).toBe(0)
      expect(text(section())).toContain('No agent use in this period.')
      expect(section().querySelector('table')).toBeNull()
    })

    it('says when the tokens could not be loaded and loads them again when asked, with the sizes still shown', () => {
      agentService.getTokenUsage.mockReturnValue(throwError(() => new Error('Not found')))
      create()

      expect(section().querySelector('[role="alert"]').textContent).toContain('The token usage could not be loaded.')
      expect(rowNames()).toEqual(['Large', 'Medium', 'Small'])

      agentService.getTokenUsage.mockReturnValue(of(tokenUsage))
      const retry = [...section().querySelectorAll('button')].find((button) => button.textContent.trim() === 'Retry')
      retry.click()
      fixture.detectChanges()

      expect(rows('organizations').length).toBe(2)
      expect(section().querySelector('[role="alert"]')).toBeNull()
    })
  })
})
