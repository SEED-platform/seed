import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import type { Chart, ChartConfiguration } from 'chart.js'
import { BehaviorSubject } from 'rxjs'
import type { Mock, MockInstance } from 'vitest'
import type { AgentDistribution } from '@seed/api'
import { ConfigService } from '@seed/services'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { AgentDistributionComponent } from './agent-distribution.component'
import { AgentPlotExportService } from './agent-plot-export.service'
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

const distribution: AgentDistribution = {
  title: 'Office',
  metric: 'Site EUI',
  unit: 'kBtu/ft²/year',
  x: [20, 40, 60, 80],
  density: [0.01, 0.03, 0.02, 0.005],
  percentiles: { 5: 27.63, 25: 38.9, 50: 46.6, 75: 60.05, 95: 100.77 },
  benchmark: {
    type: 'Office',
    level: 'subcategory',
    size: '200,000 - 499,999',
    age: '1980-1999',
    sample: '1,000-2,499',
    year: 2023,
    source: 'ENERGY STAR Data Explorer',
    relaxed: [],
    compared_with: 'Office buildings of 200,000 - 499,999 ft², built 1980-1999',
  },
  marker: { name: 'This property', value: 48.8, percentile: 55.7 },
  histogram: null,
  buildings: null,
}

describe('AgentDistributionComponent', () => {
  let fixture: ComponentFixture<AgentDistributionComponent>
  let scheme$: BehaviorSubject<'dark' | 'light'>
  // Making an image needs a canvas that jsdom has not
  let plotExport: { downloadDistribution: Mock<AgentPlotExportService['downloadDistribution']> }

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
    plotExport = { downloadDistribution: vi.fn<AgentPlotExportService['downloadDistribution']>().mockResolvedValue(undefined) }
    await TestBed.configureTestingModule({
      imports: [AgentDistributionComponent, getTranslocoTestingModule()],
      providers: [
        { provide: ConfigService, useValue: { scheme$ } },
        { provide: AgentPlotExportService, useValue: plotExport },
        { provide: CHART_LIBRARY, useValue: () => Promise.resolve(FakeChart as unknown as typeof Chart) },
      ],
    }).compileComponents()

    fixture = TestBed.createComponent(AgentDistributionComponent)
    fixture.componentRef.setInput('distribution', distribution)
  })

  it('draws the curve and a line where the property is, on a linear EUI axis with its unit', async () => {
    const { config, canvas } = await drawing(1)

    expect(config.type).toBe('line')
    expect(config.data.datasets.map((dataset) => dataset.label)).toEqual(['ENERGY STAR Data Explorer', 'This property'])
    const x = config.options.scales.x as { type: string; title: { display: boolean; text: string } }
    expect([x.type, x.title.display, x.title.text]).toEqual(['linear', true, 'kBtu/ft²/year'])
    expect(config.options.scales.y.display).toBe(false)
    expect(canvas).toBe(element().querySelector('canvas'))
  })

  it('names what it shows, and where the data is from, for a screen reader and for everyone', async () => {
    await drawing(1)

    const name = 'Site EUI among Office buildings of 200,000 - 499,999 ft², built 1980-1999'
    expect(element().querySelector('figcaption').textContent).toContain(name)
    expect(element().querySelector('canvas').getAttribute('aria-label')).toBe(name)
    expect(element().querySelector('canvas').getAttribute('role')).toBe('img')
    expect(text()).toContain('ENERGY STAR Data Explorer, 2023: 1,000-2,499 buildings')
  })

  it('shows the percentiles as a table, and where the property is', async () => {
    await drawing(1)

    expect(text()).not.toContain('higher than')
    const rows = [...element().querySelectorAll('tbody tr')].map((row) => [...row.querySelectorAll('th, td')].map((cell) => cell.textContent.trim()))
    expect(rows).toEqual([
      ['5th', '27.63'],
      ['25th', '38.9'],
      ['50th', '46.6'],
      ['75th', '60.05'],
      ['95th', '100.77'],
      ['This property', '48.8'],
    ])
  })

  it("shows the median of an inventory's buildings in the table, and no property", async () => {
    fixture.componentRef.setInput('distribution', {
      ...distribution,
      marker: null,
      histogram: { edges: [0, 50, 100], density: [0.04, 0.01], above: 1 },
      buildings: { count: 24, median: 52.1, above_median: 0.708 },
    })
    const { config } = await drawing(1)

    expect(config.data.datasets.map((dataset) => dataset.label)).toEqual(['ENERGY STAR Data Explorer', 'Your buildings', 'Median of your buildings'])
    const rows = [...element().querySelectorAll('tbody tr')].map((row) => [...row.querySelectorAll('th, td')].map((cell) => cell.textContent.trim()))
    expect(rows.at(-1)).toEqual(['Median of your buildings', '52.1'])
    expect(text()).not.toContain('This property')
  })

  it('has no year in the source when the data has none', async () => {
    fixture.componentRef.setInput('distribution', { ...distribution, benchmark: { ...distribution.benchmark, year: null } })
    await drawing(1)

    expect(text()).toContain('ENERGY STAR Data Explorer: 1,000-2,499 buildings')
    expect(text()).not.toContain('null')
  })

  describe('saving', () => {
    const button = (label: string) => [...element().querySelectorAll('button')].find((item) => item.textContent.trim() === label)
    let click: MockInstance<HTMLAnchorElement['click']>

    beforeEach(() => {
      click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined)
      vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:test')
      vi.spyOn(URL, 'revokeObjectURL').mockReturnValue(undefined)
    })

    it('saves the plot as an image', async () => {
      fixture.componentRef.setInput('subject', 'Main Street Tower')
      await drawing(1)

      button('Download plot').click()

      expect(plotExport.downloadDistribution).toHaveBeenCalledExactlyOnceWith({ distribution, subject: 'Main Street Tower' })
    })

    it('saves the percentiles, and where the property is, as a CSV file named for the metric and the property type', async () => {
      await drawing(1)

      button('Download as CSV').click()

      const [blob] = vi.mocked(URL.createObjectURL).mock.lastCall as [Blob]
      expect((click.mock.contexts.at(-1) as HTMLAnchorElement).download).toBe('site-eui-office-distribution.csv')
      expect(await blob.text()).toBe(
        [
          '"Percentile","Site EUI (kBtu/ft²/year)"',
          '"5th","27.63"',
          '"25th","38.9"',
          '"50th","46.6"',
          '"75th","60.05"',
          '"95th","100.77"',
          '"This property","48.8"',
        ].join('\n'),
      )
    })
  })

  it('draws again, in the colors of the scheme, when the scheme changes', async () => {
    const light = await drawing(1)
    scheme$.next('dark')
    const dark = await drawing(2)

    expect(destroyed).toHaveBeenCalledTimes(1)
    expect(light.config.data.datasets[0].borderColor).not.toBe(dark.config.data.datasets[0].borderColor)
  })

  it('reads a line as its value and the unit in the tooltip, and the curve not at all', async () => {
    const { config } = await drawing(1)
    const tooltip = config.options.plugins.tooltip as {
      filter: (item: { dataset: { pointRadius?: unknown } }) => boolean;
      callbacks: { label: (item: { dataset: { label: string }; parsed: { x: number } }) => string };
    }

    expect(tooltip.filter({ dataset: config.data.datasets[0] })).toBe(false)
    expect(tooltip.filter({ dataset: config.data.datasets[1] })).toBe(true)
    expect(tooltip.callbacks.label({ dataset: { label: 'This property' }, parsed: { x: 1234.5678 } })).toBe('This property: 1,234.57 kBtu/ft²/year')
  })

  it('lets go of the chart when it goes', async () => {
    await drawing(1)
    fixture.destroy()

    expect(destroyed).toHaveBeenCalledTimes(1)
  })
})
