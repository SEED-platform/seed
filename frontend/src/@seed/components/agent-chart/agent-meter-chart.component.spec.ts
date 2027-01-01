import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import type { Chart, ChartConfiguration } from 'chart.js'
import { BehaviorSubject } from 'rxjs'
import type { AgentChangePointModel, AgentMeterChart } from '@seed/api'
import { applyAgentEvent, newAgentTurn, parseAgentEventLine } from '@seed/api'
import { ConfigService } from '@seed/services'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { AgentMeterChartComponent } from './agent-meter-chart.component'
import { meterRows, modelConfiguration, modelName, monthlyConfiguration } from './agent-meter-chart.utils'
import { AgentPlotExportService } from './agent-plot-export.service'
import { CHART_LIBRARY } from './chart-library'

// jsdom has no canvas, so what the component asks of the chart library is what is checked
const drawn: { canvas: HTMLCanvasElement; config: ChartConfiguration }[] = []

class FakeChart {
  destroy = vi.fn()

  constructor(canvas: HTMLCanvasElement, config: ChartConfiguration) {
    drawn.push({ canvas, config })
  }
}

const gasModel: AgentChangePointModel = {
  fuel: 'Natural Gas',
  kind: '3PH',
  intercept: 100,
  heating_slope: 20,
  heating_change_point: 60,
  cooling_slope: null,
  cooling_change_point: null,
  r2: 0.95,
  cv_rmse: 0.08,
  months: 24,
  points: [
    { month: '2023-01', temperature: 30, value: 700 },
    { month: '2023-07', temperature: 78, value: 100 },
  ],
  line: [
    { temperature: 30, value: 700 },
    { temperature: 60, value: 100 },
    { temperature: 78, value: 100 },
  ],
}

const meterChart: AgentMeterChart = {
  unit: 'kBtu',
  temperature_unit: '°F',
  weather: 'NOAA hourly weather observations (GHCNh), station USW00013743, 3.8 km from the building',
  fuels: ['Electric - Grid', 'Natural Gas'],
  months: [
    { month: '2023-01', label: 'Jan 2023', partial: false, temperature: 30, values: { 'Electric - Grid': 500, 'Natural Gas': 21700 } },
    { month: '2023-02', label: 'Feb 2023', partial: true, temperature: null, values: { 'Electric - Grid': 450, 'Natural Gas': 0 } },
  ],
  models: [gasModel],
}

const labels = { month: 'Month', partial: 'Partial month of readings', temperature: 'Outdoor temperature', dailyUse: 'kBtu/day' }

describe('agent meter charts', () => {
  it('stacks the fuels by month, with the temperature on its own axis', () => {
    const config = monthlyConfiguration({ chart: meterChart, scheme: 'light', labels })

    expect(config.data.labels).toEqual(['Jan 2023', 'Feb 2023'])
    expect(config.data.datasets.map((dataset) => dataset.label)).toEqual(['Electric - Grid', 'Natural Gas', 'Outdoor temperature'])
    expect(config.data.datasets[1].data).toEqual([21700, 0])
    expect(config.data.datasets[2].data).toEqual([30, null])
    expect(config.data.datasets[2]).toMatchObject({ yAxisID: 'temperature' })
  })

  it('leaves a gap for a fuel without readings in a month', () => {
    const months = [meterChart.months[0], { ...meterChart.months[1], values: { 'Electric - Grid': 450 } }]
    const config = monthlyConfiguration({ chart: { ...meterChart, months }, scheme: 'light', labels })

    expect(config.data.datasets[1].data).toEqual([21700, null])
    expect(meterRows({ chart: { ...meterChart, months }, labels })[2]).toEqual(['2023-02', 'yes', '', 450, ''])
  })

  it('leaves the temperature out when there is none', () => {
    const months = meterChart.months.map((month) => ({ ...month, temperature: null }))
    const config = monthlyConfiguration({ chart: { ...meterChart, months, weather: null, models: [] }, scheme: 'dark', labels })

    expect(config.data.datasets.map((dataset) => dataset.label)).toEqual(['Electric - Grid', 'Natural Gas'])
  })

  it('draws each model as its months and a line through its change points, one color for each year', () => {
    const config = modelConfiguration({ chart: meterChart, scheme: 'light', labels })
    expect(config.data.datasets.map((dataset) => dataset.label)).toEqual(['Natural Gas', 'Natural Gas (3PH)'])
    expect(config.data.datasets[1].data).toEqual([
      { x: 30, y: 700 },
      { x: 60, y: 100 },
      { x: 78, y: 100 },
    ])

    const yearly = { ...meterChart, models: [{ ...gasModel, year: 2022 }, { ...gasModel, year: 2023 }] }
    const datasets = modelConfiguration({ chart: yearly, scheme: 'light', labels }).data.datasets
    expect(datasets.map((dataset) => dataset.label)).toEqual(['Natural Gas 2022', 'Natural Gas 2022 (3PH)', 'Natural Gas 2023', 'Natural Gas 2023 (3PH)'])
    expect(datasets[0].backgroundColor).not.toEqual(datasets[2].backgroundColor)
    expect(modelName({ ...gasModel, year: 2023 })).toBe('Natural Gas 2023')
  })

  it('writes the months as rows, with names that cannot run as formulas', () => {
    const rows = meterRows({ chart: { ...meterChart, fuels: ['=Gas'], months: [{ ...meterChart.months[1], values: { '=Gas': 3 } }] }, labels })

    expect(rows).toEqual([
      ['Month', 'Partial month of readings', 'Outdoor temperature (°F)', "'=Gas (kBtu)"],
      ['2023-02', 'yes', '', 3],
    ])
  })

  it('is read from the stream and kept with the answer', () => {
    const event = parseAgentEventLine(JSON.stringify({ type: 'meter_chart', ...meterChart }))
    expect(event?.type).toBe('meter_chart')
    expect(applyAgentEvent(newAgentTurn(), event).meterCharts).toEqual([meterChart])
    expect(parseAgentEventLine(JSON.stringify({ type: 'meter_chart', fuels: [], months: 'no' }))).toBeNull()
  })
})

describe('AgentMeterChartComponent', () => {
  let fixture: ComponentFixture<AgentMeterChartComponent>
  let plotExport: { downloadImage: ReturnType<typeof vi.fn> }

  const buttons = () => [...(fixture.nativeElement as HTMLElement).querySelectorAll('button')]
  const button = (text: string) => buttons().find((item) => item.textContent.trim() === text)

  beforeEach(async () => {
    drawn.length = 0
    plotExport = { downloadImage: vi.fn().mockResolvedValue(undefined) }
    await TestBed.configureTestingModule({
      imports: [AgentMeterChartComponent, getTranslocoTestingModule()],
      providers: [
        { provide: ConfigService, useValue: { scheme$: new BehaviorSubject<'dark' | 'light'>('light') } },
        { provide: CHART_LIBRARY, useValue: () => Promise.resolve(FakeChart as unknown as typeof Chart) },
        { provide: AgentPlotExportService, useValue: plotExport },
      ],
    }).compileComponents()
    fixture = TestBed.createComponent(AgentMeterChartComponent)
  })

  it('draws the months and the models, and lists each model', async () => {
    fixture.componentRef.setInput('chart', meterChart)
    fixture.detectChanges()
    await vi.waitFor(() => {
      expect(drawn).toHaveLength(2)
    })

    expect(drawn.map(({ config }) => config.type)).toEqual(['bar', 'scatter'])
    const element = fixture.nativeElement as HTMLElement
    const cells = [...element.querySelectorAll('tbody tr:first-child th, tbody tr:first-child td')].map((cell) => cell.textContent.trim())
    expect(cells).toEqual(['Natural Gas', '3PH', '100', '60', '20', '–', '0.95', '8%', '24'])
    expect(element.textContent).not.toContain("Outside CalTRACK's data sufficiency rules")
    expect(element.textContent).toContain('Outdoor temperatures: NOAA hourly weather observations (GHCNh), station USW00013743, 3.8 km from the building')
  })

  it('marks a model whose months are outside the CalTRACK rules', async () => {
    fixture.componentRef.setInput('chart', { ...meterChart, models: [{ ...gasModel, issues: ['some months are missing'] }] })
    fixture.detectChanges()
    await vi.waitFor(() => {
      expect(drawn).toHaveLength(2)
    })

    const element = fixture.nativeElement as HTMLElement
    expect(element.querySelector('tbody th')?.textContent.replace(/\s+/g, ' ').trim()).toBe('Natural Gas *')
    expect(element.textContent).toContain("Outside CalTRACK's data sufficiency rules")
  })

  it('draws only the months when there is no model', async () => {
    fixture.componentRef.setInput('chart', { ...meterChart, models: [], weather: null })
    fixture.detectChanges()
    await vi.waitFor(() => {
      expect(drawn).toHaveLength(1)
    })

    expect((fixture.nativeElement as HTMLElement).querySelector('table')).toBeNull()
    expect(buttons().map((item) => item.textContent.trim())).toEqual(['Download monthly plot', 'Download as CSV'])
  })

  it('saves each plot as an image, one at a time', async () => {
    fixture.componentRef.setInput('chart', meterChart)
    fixture.componentRef.setInput('subject', 'Main Street Tower')
    fixture.detectChanges()
    expect(buttons().map((item) => item.textContent.trim())).toEqual([
      'Download monthly plot',
      'Download change-point plot',
      'Download as CSV',
    ])

    let finish: () => void = () => undefined
    plotExport.downloadImage.mockReturnValue(new Promise<void>((resolve) => (finish = resolve)))
    button('Download change-point plot').click()
    fixture.detectChanges()
    expect(plotExport.downloadImage).toHaveBeenCalledWith(
      expect.objectContaining({ plot: 'models', subtitle: 'Main Street Tower', filename: 'main-street-tower-change-point-models.png' }),
    )
    // Neither plot can be asked for again until the image is saved
    expect(button('Download monthly plot').disabled).toBe(true)
    expect(button('Download change-point plot').getAttribute('aria-busy')).toBe('true')

    finish()
    await vi.waitFor(() => {
      fixture.detectChanges()
      expect(button('Download monthly plot').disabled).toBe(false)
    })
    button('Download monthly plot').click()
    expect(plotExport.downloadImage).toHaveBeenLastCalledWith(expect.objectContaining({ plot: 'monthly' }))
  })
})
