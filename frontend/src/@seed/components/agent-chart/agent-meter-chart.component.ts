import { DecimalPipe, PercentPipe } from '@angular/common'
import type { ElementRef, OnDestroy } from '@angular/core'
import { ChangeDetectionStrategy, Component, computed, effect, inject, input, signal, viewChild } from '@angular/core'
import { toSignal } from '@angular/core/rxjs-interop'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import type { Chart } from 'chart.js'
import type { AgentMeterChart } from '@seed/api'
import { agentFileBase } from '@seed/api'
import { MaterialImports } from '@seed/materials'
import { ConfigService } from '@seed/services'
import { csvDownloadRows } from '@seed/utils'
import type { AgentChartScheme } from './agent-chart.utils'
import type { AgentMeterChartLabels, AgentMeterPlot } from './agent-meter-chart.utils'
import { changePoints, meterChartLabels, meterImages, meterRows, modelConfiguration, modelName, monthlyConfiguration } from './agent-meter-chart.utils'
import { AgentPlotExportService } from './agent-plot-export.service'
import { CHART_LIBRARY } from './chart-library'

/**
 * A property's metered energy by month, as bars stacked by fuel with the month's mean outdoor temperature, and, when there
 * are models, each fuel's average daily use against the temperature with its change-point model. Each plot can be saved as
 * an image, and the months as a CSV file.
 */
@Component({
  selector: 'seed-agent-meter-chart',
  templateUrl: './agent-meter-chart.component.html',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [DecimalPipe, MaterialImports, PercentPipe, TranslocoDirective],
})
export class AgentMeterChartComponent implements OnDestroy {
  private _configService = inject(ConfigService)
  private _exportService = inject(AgentPlotExportService)
  private _loadChart = inject(CHART_LIBRARY)
  private _transloco = inject(TranslocoService)
  private _charts: Chart[] = []
  // Which drawing is the latest, so that one that waited for the library does not replace a newer one
  private _drawing = 0

  chart = input.required<AgentMeterChart>()
  // What the chart is of, e.g., the property's name, which its file is named after
  subject = input('')

  readonly changePoints = changePoints
  readonly modelName = modelName
  readonly hasModels = computed(() => this.chart().models.length > 0)
  readonly hasIssues = computed(() => this.chart().models.some((model) => model.issues?.length))
  // The plot being saved as an image, if any
  readonly downloading = signal<AgentMeterPlot | null>(null)

  private readonly _monthly = viewChild<ElementRef<HTMLCanvasElement>>('monthly')
  private readonly _models = viewChild<ElementRef<HTMLCanvasElement>>('models')
  private readonly _scheme = toSignal(this._configService.scheme$, { initialValue: 'light' as const })

  constructor() {
    effect(() => {
      void this._draw({
        chart: this.chart(),
        scheme: this._scheme(),
        monthly: this._monthly()?.nativeElement,
        models: this._models()?.nativeElement,
      })
    })
  }

  async downloadImage(plot: AgentMeterPlot) {
    this.downloading.set(plot)
    const translate = (key: string) => this._transloco.translate(key)
    const image = meterImages({ chart: this.chart(), subject: this.subject(), translate }).find((found) => found.plot === plot)
    if (image) await this._exportService.downloadImage(image)
    this.downloading.set(null)
  }

  downloadValues() {
    csvDownloadRows({
      title: agentFileBase([this.subject(), 'meter data by month']),
      rows: meterRows({ chart: this.chart(), labels: this._labels() }),
    })
  }

  ngOnDestroy() {
    this._drawing++
    this._destroyCharts()
  }

  private _labels(): AgentMeterChartLabels {
    return meterChartLabels((key) => this._transloco.translate(key))
  }

  private _destroyCharts() {
    for (const chart of this._charts) chart.destroy()
    this._charts = []
  }

  private async _draw({
    chart,
    scheme,
    monthly,
    models,
  }: {
    chart: AgentMeterChart;
    scheme: AgentChartScheme;
    monthly?: HTMLCanvasElement;
    models?: HTMLCanvasElement;
  }) {
    if (!monthly) return

    const drawing = ++this._drawing
    const Chart = await this._loadChart()
    if (drawing !== this._drawing) return

    this._destroyCharts()
    const labels = this._labels()
    this._charts.push(new Chart(monthly, monthlyConfiguration({ chart, scheme, labels })))
    if (models && chart.models.length) this._charts.push(new Chart(models, modelConfiguration({ chart, scheme, labels })))
  }
}
