import { TestBed } from '@angular/core/testing'
import type { Chart, ChartConfiguration } from 'chart.js'
import type { Mock, MockInstance } from 'vitest'
import type { AgentChart, AgentDistribution } from '@seed/api'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { CHART_COLORS } from './agent-chart.utils'
import { AgentPlotExportService } from './agent-plot-export.service'
import { CHART_LIBRARY } from './chart-library'

// jsdom has no canvas, so what the service asks of the chart library, and of the canvas, is what is checked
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
  points: [{ cycle_id: 1, cycle: '2021', start: '2021-01-01', value: 100 }],
}

const distribution: AgentDistribution = {
  title: 'Office',
  metric: 'Site EUI',
  unit: 'kBtu/ft²/year',
  x: [20, 40],
  density: [0.01, 0.03],
  percentiles: { 5: 27.63, 25: 38.9, 50: 46.6, 75: 60.05, 95: 100.77 },
  benchmark: {
    type: 'Office',
    level: 'subcategory',
    size: 'All',
    age: 'All',
    sample: '1,000-2,499',
    year: 2023,
    source: 'ENERGY STAR Data Explorer',
    relaxed: [],
    compared_with: 'Office buildings',
  },
  marker: { name: 'This property', value: 48.8, percentile: 55.7 },
  histogram: null,
  buildings: null,
}

describe('AgentPlotExportService', () => {
  let service: AgentPlotExportService
  let snackBar: { alert: Mock }
  let toBlob: MockInstance<HTMLCanvasElement['toBlob']>
  let click: MockInstance<HTMLAnchorElement['click']>

  const savedName = () => (click.mock.contexts.at(-1) as HTMLAnchorElement).download
  const savedBlob = () => (vi.mocked(URL.createObjectURL).mock.lastCall as [Blob])[0]

  beforeEach(() => {
    drawn.length = 0
    destroyed.mockClear()
    snackBar = { alert: vi.fn() }
    toBlob = vi.spyOn(HTMLCanvasElement.prototype, 'toBlob').mockImplementation((callback) => {
      callback(new Blob(['png'], { type: 'image/png' }))
    })
    click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined)
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:test')
    vi.spyOn(URL, 'revokeObjectURL').mockReturnValue(undefined)
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        { provide: CHART_LIBRARY, useValue: () => Promise.resolve(FakeChart as unknown as typeof Chart) },
        { provide: SnackBarService, useValue: snackBar },
      ],
    })
    service = TestBed.inject(AgentPlotExportService)
  })

  it('makes an image of a chart, named for the property and what it shows, off screen and in the light colors', async () => {
    const file = await service.chartFile({ chart, subject: 'Main Street Tower' })

    expect(file.filename).toBe('main-street-tower-site-eui-by-cycle.png')
    expect(file.blob.type).toBe('image/png')
    expect(drawn).toHaveLength(1)
    const { canvas, config } = drawn[0]
    expect(canvas.isConnected).toBe(false)
    expect([canvas.width, canvas.height]).toEqual([1000, 560])
    expect(config.data.datasets[0].borderColor).toBe(CHART_COLORS.light.line)
    expect(config.options).toEqual(expect.objectContaining({ responsive: false, animation: false }))
    expect(config.options.plugins.title).toEqual(expect.objectContaining({ display: true, text: 'Site EUI by cycle' }))
    expect(config.options.plugins.subtitle).toEqual(expect.objectContaining({ display: true, text: 'Main Street Tower' }))
    // On white, not on nothing
    expect(config.plugins.map(({ id }) => id)).toEqual(['agentWhiteBackground'])
    expect(destroyed).toHaveBeenCalledOnce()
  })

  it('has no subtitle for a chart that is not of a property', async () => {
    const file = await service.chartFile({ chart, subject: '' })

    expect(file.filename).toBe('site-eui-by-cycle.png')
    expect(drawn[0].config.options.plugins.subtitle).toEqual(expect.objectContaining({ display: false }))
  })

  it('makes an image of a distribution, with where the data is from', async () => {
    const file = await service.distributionFile({ distribution, subject: 'Main Street Tower' })

    expect(file.filename).toBe('main-street-tower-site-eui-office-distribution.png')
    const { config } = drawn[0]
    expect(config.options.plugins.title).toEqual(expect.objectContaining({ text: 'Site EUI among Office buildings' }))
    expect(config.options.plugins.subtitle).toEqual(
      expect.objectContaining({ text: 'ENERGY STAR Data Explorer, 2023: 1,000-2,499 buildings' }),
    )
    expect(config.data.datasets.map((dataset) => dataset.label)).toEqual(['ENERGY STAR Data Explorer', 'This property'])
  })

  it('saves the image of one plot', async () => {
    await service.downloadChart({ chart, subject: '' })

    expect(savedName()).toBe('site-eui-by-cycle.png')
    expect(savedBlob().type).toBe('image/png')
  })

  it('saves the plots of an answer in one zip file, with a name for each that no other has', async () => {
    await service.downloadAll({
      plots: { charts: [chart, { ...chart, field_id: 'site_eui_2' }], distributions: [distribution] },
      subject: 'Main Street Tower',
      zipBase: 'main-street-tower-plot-site-eui-plots',
    })

    expect(savedName()).toBe('main-street-tower-plot-site-eui-plots.zip')
    expect(savedBlob().type).toBe('application/zip')
    const entries = new TextDecoder('latin1').decode(await savedBlob().arrayBuffer())
    for (const name of [
      'main-street-tower-site-eui-by-cycle.png',
      'main-street-tower-site-eui-by-cycle-2.png',
      'main-street-tower-site-eui-office-distribution.png',
    ]) {
      expect(entries).toContain(name)
    }
  })

  it('says so when an image cannot be made, and saves nothing', async () => {
    toBlob.mockImplementation((callback) => {
      callback(null)
    })

    await service.downloadChart({ chart, subject: '' })

    expect(snackBar.alert).toHaveBeenCalledExactlyOnceWith('The plot could not be downloaded')
    expect(click).not.toHaveBeenCalled()
    // The chart is let go of, though it made nothing
    expect(destroyed).toHaveBeenCalledOnce()
  })
})
