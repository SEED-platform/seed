import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { provideRouter } from '@angular/router'
import { of, throwError } from 'rxjs'
import type { AgentAdminOrganization, AgentAdminUsage } from '@seed/api'
import { AgentService } from '@seed/api'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { AgentAdminComponent } from './agent-admin.component'

const organization = (id: number, name: string, tokens: number): AgentAdminOrganization => ({
  id,
  name,
  parent_org_id: null,
  agent_enabled: id !== 2,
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

describe('AgentAdminComponent', () => {
  let fixture: ComponentFixture<AgentAdminComponent>
  let component: AgentAdminComponent
  let agentService: jasmine.SpyObj<AgentService>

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
    agentService = jasmine.createSpyObj<AgentService>('AgentService', ['getAdminUsage'])
    agentService.getAdminUsage.and.returnValue(of(usage))
    await TestBed.configureTestingModule({
      imports: [
        AgentAdminComponent,
        MatIconTestingModule,
        getTranslocoTestingModule({ 'Total ({{count}} organizations)': 'Total ({{count}} organizations)' }),
      ],
      providers: [provideRouter([]), { provide: AgentService, useValue: agentService }],
    }).compileComponents()
  })

  it('lists the organizations by tokens, largest first, with numbers separated by thousands', () => {
    create()

    expect(rowNames()).toEqual(['Large', 'Medium', 'Small'])
    expect(element().textContent).toContain('1,234,567')
    expect(element().textContent).toContain('embedding-model')
  })

  it('shows the totals, with the library and the documents separately', () => {
    create()

    expect(footer()).toContain('Total (3 organizations)')
    expect(footer()).toContain('1,286,567')
    expect(footer()).toContain('80%')
    expect(component.totals()).toEqual(jasmine.objectContaining({ libraryTokens: 1_283_567, documentTokens: 3000, tokens: 1_286_567 }))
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
    agentService.getAdminUsage.and.returnValue(throwError(() => new Error('Forbidden')))
    create()

    expect(element().textContent).toContain('The agent usage could not be loaded.')
    expect(element().querySelector('tr[mat-row]')).toBeNull()

    agentService.getAdminUsage.and.returnValue(of(usage))
    const retry = [...element().querySelectorAll('button')].find((button) => button.textContent.trim() === 'Retry')
    retry.click()
    fixture.detectChanges()

    expect(rowNames()).toEqual(['Large', 'Medium', 'Small'])
    expect(element().textContent).not.toContain('could not be loaded')
  })

  it('says when there are no organizations', () => {
    agentService.getAdminUsage.and.returnValue(of({ ...usage, organizations: [], embedding_model: null }))
    create()

    expect(element().textContent).toContain('No organizations found.')
    expect(element().textContent).toContain('None (keyword search only)')
  })
})
