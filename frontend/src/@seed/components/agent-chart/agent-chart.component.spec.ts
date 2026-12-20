import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import type { Chart, ChartConfiguration } from 'chart.js'
import { BehaviorSubject } from 'rxjs'
import type { AgentChart } from '@seed/api'
import { ConfigService } from '@seed/services'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { AgentChartComponent } from './agent-chart.component'
import { CHART_LIBRARY } from './chart-library'

// jsdom has no canvas, so what the component asks of the chart library is what is checked
const drawn: { canvas: HTMLCanvasElement; config: ChartConfiguration<'line'> }[] = []
const destroyed = vi.fn()

class FakeChart {
  destroy = destroyed

  constructor(canvas: HTMLCanvasElement, config: ChartConfiguration<'line'>) {
    drawn.push({ canvas, config })
  }
}

const chart: AgentChart = {
  field: 'Site EUI',
  field_id: 'site_eui_1',
  unit: 'kBtu/ft²/yr',
  points: [
    { cycle_id: 1, cycle: '2021', start: '2021-01-01', value: 100 },
    { cycle_id: 2, cycle: '2022', start: '2022-01-01', value: null },
    { cycle_id: 3, cycle: '2023', start: '2023-01-01', value: 80.125 },
  ],
}

describe('AgentChartComponent', () => {
  let fixture: ComponentFixture<AgentChartComponent>
  let scheme$: BehaviorSubject<'dark' | 'light'>

  const element = () => fixture.nativeElement as HTMLElement
  const text = () => element().textContent.replace(/\s+/g, ' ')
  const drawing = async (count: number) => {
    fixture.detectChanges()
    await vi.waitFor(() => {
      expect(drawn).toHaveLength(count)
    })
    return drawn.at(-1)
  }

  beforeEach(async () => {
    drawn.length = 0
    destroyed.mockClear()
    scheme$ = new BehaviorSubject<'dark' | 'light'>('light')
    await TestBed.configureTestingModule({
      imports: [AgentChartComponent, getTranslocoTestingModule()],
      providers: [
        { provide: ConfigService, useValue: { scheme$ } },
        { provide: CHART_LIBRARY, useValue: () => Promise.resolve(FakeChart as unknown as typeof Chart) },
      ],
    }).compileComponents()

    fixture = TestBed.createComponent(AgentChartComponent)
    fixture.componentRef.setInput('chart', chart)
  })

  it('draws a line of the values with a point for each cycle, and a gap where a cycle has none', async () => {
    const { config, canvas } = await drawing(1)

    expect(config.type).toBe('line')
    expect(config.data.labels).toEqual(['2021', '2022', '2023'])
    expect(config.data.datasets).toHaveLength(1)
    expect(config.data.datasets[0].data).toEqual([100, null, 80.125])
    expect(config.data.datasets[0].spanGaps).toBe(false)
    expect(canvas).toBe(element().querySelector('canvas'))
  })

  it('names the chart for a screen reader and says the unit on the value axis', async () => {
    const { config } = await drawing(1)

    expect(element().querySelector('canvas').getAttribute('aria-label')).toBe('Site EUI by cycle')
    expect(element().querySelector('canvas').getAttribute('role')).toBe('img')
    expect(config.options.scales.y.title).toEqual(expect.objectContaining({ display: true, text: 'kBtu/ft²/yr' }))
  })

  it('shows the values as a table, with the cycles that have none', async () => {
    await drawing(1)

    const rows = [...element().querySelectorAll('tbody tr')].map((row) => [...row.querySelectorAll('th, td')].map((cell) => cell.textContent.trim()))
    expect(rows).toEqual([
      ['2021', '100'],
      ['2022', 'No value'],
      ['2023', '80.13'],
    ])
    expect(text()).toContain('kBtu/ft²/yr')
  })

  it('has no unit title when the values have none', async () => {
    fixture.componentRef.setInput('chart', { ...chart, unit: '' })
    const { config } = await drawing(1)

    expect(config.options.scales.y.title).toEqual(expect.objectContaining({ display: false }))
    expect(text()).toContain('Value')
  })

  it('draws again, in the colors of the scheme, when the scheme changes', async () => {
    const light = await drawing(1)
    scheme$.next('dark')
    const dark = await drawing(2)

    expect(destroyed).toHaveBeenCalledTimes(1)
    expect(light.config.data.datasets[0].borderColor).not.toBe(dark.config.data.datasets[0].borderColor)
  })

  it('draws the new values when the chart changes', async () => {
    await drawing(1)
    fixture.componentRef.setInput('chart', { ...chart, points: [chart.points[0]] })
    const { config } = await drawing(2)

    expect(config.data.labels).toEqual(['2021'])
  })

  it('shows the values in the unit with its tooltip', async () => {
    const { config } = await drawing(1)
    const label = (config.options.plugins.tooltip.callbacks as { label: (item: { parsed: { y: number } }) => string }).label

    expect(label({ parsed: { y: 1234.5678 } })).toBe('1,234.57 kBtu/ft²/yr')
  })

  it('lets go of the chart when it goes', async () => {
    await drawing(1)
    fixture.destroy()

    expect(destroyed).toHaveBeenCalledTimes(1)
  })
})
