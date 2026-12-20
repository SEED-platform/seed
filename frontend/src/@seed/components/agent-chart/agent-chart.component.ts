import { DecimalPipe } from '@angular/common'
import type { ElementRef, OnDestroy } from '@angular/core'
import { ChangeDetectionStrategy, Component, effect, inject, input, signal, viewChild } from '@angular/core'
import { toSignal } from '@angular/core/rxjs-interop'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import type { Chart } from 'chart.js'
import type { AgentChart } from '@seed/api'
import { MaterialImports } from '@seed/materials'
import { ConfigService } from '@seed/services'
import { csvDownloadRows } from '@seed/utils'
import { chartConfiguration, chartFileBase, chartRows } from './agent-chart.utils'
import { AgentPlotExportService } from './agent-plot-export.service'
import { CHART_LIBRARY } from './chart-library'

/**
 * A value of a property over the cycles it is in, as a line with a point for each cycle, and the values as a table. The
 * chart can be saved as an image, and its table as a CSV file. The chart library is loaded when the first chart is shown, so
 * pages without one do not carry it.
 */
@Component({
  selector: 'seed-agent-chart',
  templateUrl: './agent-chart.component.html',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [DecimalPipe, MaterialImports, TranslocoDirective],
})
export class AgentChartComponent implements OnDestroy {
  private _configService = inject(ConfigService)
  private _exportService = inject(AgentPlotExportService)
  private _loadChart = inject(CHART_LIBRARY)
  private _transloco = inject(TranslocoService)
  private _chart: Chart | null = null
  // Which drawing is the latest, so that one that waited for the library does not replace a newer one
  private _drawing = 0

  chart = input.required<AgentChart>()
  // What the chart is of, e.g., the property's name, which its files are named after
  subject = input('')

  readonly downloading = signal(false)

  private readonly _canvas = viewChild<ElementRef<HTMLCanvasElement>>('canvas')
  private readonly _scheme = toSignal(this._configService.scheme$, { initialValue: 'light' as const })

  constructor() {
    effect(() => {
      void this._draw({ chart: this.chart(), scheme: this._scheme(), canvas: this._canvas()?.nativeElement })
    })
  }

  async downloadImage() {
    this.downloading.set(true)
    await this._exportService.downloadChart({ chart: this.chart(), subject: this.subject() })
    this.downloading.set(false)
  }

  downloadValues() {
    const [chart, subject] = [this.chart(), this.subject()]
    csvDownloadRows({
      title: chartFileBase({ chart, subject }),
      rows: chartRows({ chart, labels: { cycle: this._transloco.translate('Cycle') } }),
    })
  }

  ngOnDestroy() {
    this._drawing++
    this._chart?.destroy()
    this._chart = null
  }

  private async _draw({ chart, scheme, canvas }: { chart: AgentChart; scheme: 'dark' | 'light'; canvas?: HTMLCanvasElement }) {
    if (!canvas) return

    const drawing = ++this._drawing
    const Chart = await this._loadChart()
    if (drawing !== this._drawing) return

    this._chart?.destroy()
    this._chart = new Chart(canvas, chartConfiguration({ chart, scheme }))
  }
}
