import { DecimalPipe } from '@angular/common'
import type { ElementRef, OnDestroy } from '@angular/core'
import { ChangeDetectionStrategy, Component, effect, inject, input, viewChild } from '@angular/core'
import { toSignal } from '@angular/core/rxjs-interop'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import type { Chart } from 'chart.js'
import type { AgentDistribution } from '@seed/api'
import { ConfigService } from '@seed/services'
import { DISTRIBUTION_COLORS, distributionDatasets, PERCENTS } from './agent-distribution.utils'
import { CHART_LIBRARY } from './chart-library'

/**
 * Where site EUI sits among similar buildings: the ENERGY STAR Data Explorer distribution of a property type as a curve,
 * with a line where one property is, or bars for the buildings of an inventory, and the numbers as a table. The chart
 * library is loaded when the first chart is shown, as for the other agent charts.
 */
@Component({
  selector: 'seed-agent-distribution',
  templateUrl: './agent-distribution.component.html',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [DecimalPipe, TranslocoDirective],
})
export class AgentDistributionComponent implements OnDestroy {
  private _configService = inject(ConfigService)
  private _loadChart = inject(CHART_LIBRARY)
  private _transloco = inject(TranslocoService)
  private _chart: Chart | null = null
  // Which drawing is the latest, so that one that waited for the library does not replace a newer one
  private _drawing = 0

  distribution = input.required<AgentDistribution>()

  readonly percents = PERCENTS

  private readonly _canvas = viewChild<ElementRef<HTMLCanvasElement>>('canvas')
  private readonly _scheme = toSignal(this._configService.scheme$, { initialValue: 'light' as const })

  constructor() {
    effect(() => {
      void this._draw({ distribution: this.distribution(), scheme: this._scheme(), canvas: this._canvas()?.nativeElement })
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

    const colors = DISTRIBUTION_COLORS[scheme]
    const unit = distribution.unit ? ` ${distribution.unit}` : ''
    const format = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 })
    const datasets = distributionDatasets({
      distribution,
      colors,
      labels: {
        curve: this._transloco.translate('ENERGY STAR Data Explorer'),
        buildings: this._transloco.translate('Your buildings'),
        median: this._transloco.translate('Median of your buildings'),
      },
    })
    this._chart?.destroy()
    this._chart = new Chart(canvas, {
      type: 'line',
      data: { datasets },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        parsing: false,
        interaction: { mode: 'nearest', intersect: true },
        plugins: {
          legend: { position: 'bottom', labels: { color: colors.text } },
          tooltip: {
            // The curve and the bars have no values worth reading: the lines (the only datasets with a point at their top)
            // say where a building or the median is
            filter: ({ dataset }) => Array.isArray(dataset.pointRadius),
            callbacks: { label: ({ dataset, parsed }) => `${dataset.label}: ${format.format(parsed.x ?? 0)}${unit}` },
          },
        },
        scales: {
          x: {
            type: 'linear',
            min: 0,
            ticks: { color: colors.text },
            grid: { color: colors.grid },
            title: { display: !!distribution.unit, text: distribution.unit, color: colors.text },
          },
          // A density has no values a reader needs: where the curve is high, more buildings are
          y: { display: false, min: 0 },
        },
      },
    })
  }
}
