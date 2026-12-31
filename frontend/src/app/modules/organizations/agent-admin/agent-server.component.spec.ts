import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { of } from 'rxjs'
import type { MockedObject } from 'vitest'
import type { AgentAdminConfig } from '@seed/api'
import { AgentService } from '@seed/api'
import { ConfirmationService } from '@seed/services'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { AgentServerComponent } from './agent-server.component'

const config: AgentAdminConfig = {
  settings: [
    { name: 'SEED_AGENT_ENABLED', value: true },
    { name: 'SEED_AGENT_API_KEY', value: 'set' },
    { name: 'SEED_AGENT_CHAT_MODEL', value: '' },
  ],
  llm: { reachable: true, chat_model: 'chat', embedding_model: 'embed', semantic_search: true, location: 'local', error: null },
  embeddings: { current: 1200, other_model: 30, missing: 0 },
}

describe('AgentServerComponent', () => {
  let fixture: ComponentFixture<AgentServerComponent>
  let agentService: MockedObject<AgentService>
  let confirmationService: MockedObject<ConfirmationService>

  const element = () => fixture.nativeElement as HTMLElement
  // The component's text with a space between its elements, as a reader hears it (cells of a table have no whitespace between)
  const text = () => {
    const parts: string[] = []
    const walker = document.createTreeWalker(element(), NodeFilter.SHOW_TEXT)
    for (let node = walker.nextNode(); node; node = walker.nextNode()) parts.push(node.textContent)
    return parts.join(' ').replace(/\s+/g, ' ')
  }
  const button = (label: string) => [...element().querySelectorAll('button')].find((item) => item.textContent.trim() === label)

  beforeEach(async () => {
    agentService = {
      getAdminConfig: vi.fn().mockName('AgentService.getAdminConfig').mockReturnValue(of(config)),
      testConnection: vi.fn().mockName('AgentService.testConnection'),
      adminRead: vi.fn().mockName('AgentService.adminRead'),
    } as unknown as MockedObject<AgentService>
    confirmationService = { open: vi.fn().mockName('ConfirmationService.open') } as unknown as MockedObject<ConfirmationService>
    await TestBed.configureTestingModule({
      imports: [AgentServerComponent, MatIconTestingModule, getTranslocoTestingModule()],
      providers: [
        { provide: AgentService, useValue: agentService },
        { provide: ConfirmationService, useValue: confirmationService },
      ],
    }).compileComponents()
    fixture = TestBed.createComponent(AgentServerComponent)
    fixture.detectChanges()
  })

  it('shows the settings as the server has them, and passages from another embedding model', () => {
    expect(text()).toContain('SEED_AGENT_ENABLED Yes')
    expect(text()).toContain('SEED_AGENT_API_KEY set')
    expect(text()).toContain('SEED_AGENT_CHAT_MODEL —')
    expect(text()).toContain('1,200')
    expect(text()).toContain('Some passages have vectors from another embedding model')
  })

  it('shows each step of a connection test', () => {
    agentService.testConnection.mockReturnValue(
      of([
        { step: 'configuration', ok: true, seconds: 0, detail: 'local model server' },
        { step: 'models', ok: false, seconds: 3, detail: 'Cannot reach the model server.' },
      ]),
    )

    button('Test connection').click()
    fixture.detectChanges()

    expect(text()).toContain('Configuration passed (0 s): local model server')
    expect(text()).toContain('Models failed (3 s): Cannot reach the model server.')
  })

  it('reads what is unread at once, and asks before reading everything again', () => {
    agentService.adminRead.mockReturnValue(of({ documents: 2, knowledge: 1 }))
    confirmationService.open.mockReturnValue({ afterClosed: () => of(undefined) } as ReturnType<ConfirmationService['open']>)

    button('Read unread and failed files').click()
    button('Read everything again').click()

    expect(agentService.adminRead).toHaveBeenCalledExactlyOnceWith({ mode: 'pending' })
    expect(confirmationService.open).toHaveBeenCalledTimes(1)
  })
})
