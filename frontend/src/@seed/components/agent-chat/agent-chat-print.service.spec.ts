import { TestBed } from '@angular/core/testing'
import { of } from 'rxjs'
import type { AgentChart, AgentMeterChart } from '@seed/api'
import { newAgentTurn, UserService } from '@seed/api'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { AgentPlotExportService } from '../agent-chart'
import type { AgentPrintMessage } from './agent-chat-print.service'
import { AgentChatPrintService } from './agent-chat-print.service'

const chart: AgentChart = { field: 'Site EUI', field_id: 'site_eui_1', unit: 'kBtu/ft²/yr', points: [] }
const meterChart: AgentMeterChart = {
  unit: 'kBtu',
  temperature_unit: '°F',
  weather: null,
  fuels: ['Natural Gas'],
  months: [{ month: '2023-01', label: 'Jan 2023', partial: false, temperature: 30, values: { 'Natural Gas': 100 } }],
  models: [],
}

const question = (text: string): AgentPrintMessage => ({ ...newAgentTurn(), role: 'user', text, done: true, stopped: false })
const answer = (changes: Partial<AgentPrintMessage>): AgentPrintMessage => ({
  ...newAgentTurn(),
  role: 'assistant',
  done: true,
  stopped: false,
  ...changes,
})

describe('AgentChatPrintService', () => {
  let service: AgentChatPrintService
  let plotExport: { chartFile: ReturnType<typeof vi.fn>; distributionFile: ReturnType<typeof vi.fn>; imageFile: ReturnType<typeof vi.fn> }
  let snackBar: { alert: ReturnType<typeof vi.fn> }
  let printed: ReturnType<typeof vi.fn>

  const frame = () => document.querySelector('iframe')
  const page = () => frame()?.contentDocument

  beforeEach(() => {
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:plot'), revokeObjectURL: vi.fn() }))
    printed = vi.fn()
    const file = (filename: string) => Promise.resolve({ filename, blob: new Blob(['png']) })
    plotExport = {
      chartFile: vi.fn(() => Promise.resolve({ filename: 'building-7-site-eui.png', blob: new Blob(['png']), title: 'Site EUI by cycle' })),
      distributionFile: vi.fn(() => file('distribution.png')),
      imageFile: vi.fn(({ filename, title }: { filename: string; title: string }) => Promise.resolve({ filename, title, blob: new Blob(['png']) })),
    }
    snackBar = { alert: vi.fn() }
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        { provide: AgentPlotExportService, useValue: plotExport },
        { provide: SnackBarService, useValue: snackBar },
        {
          provide: UserService,
          useValue: { currentUser$: of({ first_name: 'Ada', last_name: 'Lovelace', email: 'ada@example.com', username: 'ada' }) },
        },
      ],
    })
    service = TestBed.inject(AgentChatPrintService)
    // jsdom does not print; the frame's window is the page's own here, which is what is printed
    vi.spyOn(HTMLIFrameElement.prototype, 'contentWindow', 'get').mockReturnValue(
      Object.assign(Object.create(window) as Window, { print: printed, focus: vi.fn(), addEventListener: vi.fn() }),
    )
  })

  afterEach(() => {
    frame()?.remove()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('prints the questions and answers, their tables, sources and plots, with a footer of who, where and when', async () => {
    await service.print({
      subject: 'Building 7',
      messages: [
        question('Create a change-point model'),
        answer({
          text: '**Natural Gas**: heating model [1].\n\n| Year | Model |\n| --- | --- |\n| 2022 | heating |',
          sources: [{ n: 1, kind: 'meters', title: 'Meter readings', document_id: null, page: null, excerpt: '' }],
          charts: [chart],
          meterCharts: [meterChart],
        }),
      ],
    })

    expect(printed).toHaveBeenCalledTimes(1)
    const doc = page()
    // The name the browser suggests for the file
    expect(doc.title).toBe('building-7-agent-conversation')
    expect(doc.querySelector('h1').textContent).toBe('SEED Agent conversation')
    expect(doc.querySelector('.question').textContent).toBe('Create a change-point model')
    expect(doc.querySelector('.message strong').textContent).toBe('Natural Gas')
    expect(doc.querySelector('sup').textContent).toBe('[1]')
    expect([...doc.querySelectorAll('table.data td')].map((cell) => cell.textContent)).toEqual(['2022', 'heating'])
    expect(doc.querySelector('.sources').textContent).toBe('[1] Meter readings')
    expect([...doc.querySelectorAll('figure img')].map((image) => image.getAttribute('alt'))).toEqual([
      'Site EUI by cycle',
      'Metered energy by month',
    ])
    expect(plotExport.imageFile).toHaveBeenCalledWith(expect.objectContaining({ subtitle: 'Building 7' }))

    const footer = [...doc.querySelectorAll('.footer div')].map((line) => line.textContent)
    expect(footer[0]).toMatch(/^Printed by Ada Lovelace \(ada@example\.com\) on .*\d/)
    expect(footer[1]).toBe(window.location.href)
  })

  it('sets what the model wrote as text, never as HTML', async () => {
    await service.print({ subject: '', messages: [answer({ text: '<img src=x onerror="alert(1)"> **<b>bold</b>**' })] })

    const doc = page()
    expect(doc.querySelectorAll('img, b')).toHaveLength(0)
    expect(doc.querySelector('.message p:last-child').textContent).toBe('<img src=x onerror="alert(1)"> <b>bold</b>')
  })

  it('says so when the conversation could not be printed', async () => {
    plotExport.chartFile.mockRejectedValue(new Error('no canvas'))

    await service.print({ subject: '', messages: [answer({ charts: [chart] })] })

    expect(printed).not.toHaveBeenCalled()
    expect(frame()).toBeNull()
    expect(snackBar.alert).toHaveBeenCalledWith('The conversation could not be printed')
  })
})
