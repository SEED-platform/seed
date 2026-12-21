import { DecimalPipe } from '@angular/common'
import type { ElementRef, OnDestroy } from '@angular/core'
import { ChangeDetectionStrategy, Component, effect, inject, input, signal, viewChild } from '@angular/core'
import { toSignal } from '@angular/core/rxjs-interop'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import type { Chart } from 'chart.js'
import type { AgentDistribution } from '@seed/api'
import { MaterialImports } from '@seed/materials'
import { ConfigService } from '@seed/services'
import { csvDownloadRows } from '@seed/utils'
import { distributionConfiguration, distributionFileBase, distributionLabels, distributionRows, PERCENTS } from './agent-distribution.utils'
import { AgentPlotExportService } from './agent-plot-export.service'
import { CHART_LIBRARY } from './chart-library'

/**
 * Where site EUI sits among similar buildings: the ENERGY STAR Data Explorer distribution of a property type as a curve,
 * with a line where one property is, or bars for the buildings of an inventory, and the numbers as a table. The chart can be
 * saved as an image, and its table as a CSV file. The chart library is loaded when the first chart is shown, as for the other
 * agent charts.
 */
@Component({
  selector: 'seed-agent-distribution',
  templateUrl: './agent-distribution.component.html',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [DecimalPipe, MaterialImports, TranslocoDirective],
})
export class AgentDistributionComponent implements OnDestroy {
  private _configService = inject(ConfigService)
  private _exportService = inject(AgentPlotExportService)
  private _loadChart = inject(CHART_LIBRARY)
  private _transloco = inject(TranslocoService)
  private _chart: Chart | null = null
  // Which drawing is the latest, so that one that waited for the library does not replace a newer one
  private _drawing = 0

  distribution = input.required<AgentDistribution>()
  // What the distribution is of, e.g., the property's name, which its files are named after
  subject = input('')

  readonly downloading = signal(false)
  readonly percents = PERCENTS

  private readonly _canvas = viewChild<ElementRef<HTMLCanvasElement>>('canvas')
  private readonly _scheme = toSignal(this._configService.scheme$, { initialValue: 'light' as const })

  constructor() {
    effect(() => {
      void this._draw({ distribution: this.distribution(), scheme: this._scheme(), canvas: this._canvas()?.nativeElement })
    })
  }

  async downloadImage() {
    this.downloading.set(true)
    await this._exportService.downloadDistribution({ distribution: this.distribution(), subject: this.subject() })
    this.downloading.set(false)
  }

  downloadValues() {
    const [distribution, subject] = [this.distribution(), this.subject()]
    csvDownloadRows({
      title: distributionFileBase({ distribution, subject }),
      rows: distributionRows({ distribution, translate: (key, params) => this._transloco.translate(key, params) }),
    })
  }

  ngOnDestroy() {
    this._drawing++
    this._chart?.destroy()
    this._chart = null
  }

  private async _draw({
    distribution,
    scheme,
    canvas,
  }: {
    distribution: AgentDistribution;
    scheme: 'dark' | 'light';
    canvas?: HTMLCanvasElement;
  }) {
    if (!canvas) return

    const drawing = ++this._drawing
    const Chart = await this._loadChart()
    if (drawing !== this._drawing) return

    const labels = distributionLabels((key) => this._transloco.translate(key))
    this._chart?.destroy()
    this._chart = new Chart(canvas, distributionConfiguration({ distribution, scheme, labels }))
  }
}
