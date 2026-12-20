import { DecimalPipe } from '@angular/common'
import type { ElementRef, OnDestroy } from '@angular/core'
import { ChangeDetectionStrategy, Component, effect, inject, input, viewChild } from '@angular/core'
import { toSignal } from '@angular/core/rxjs-interop'
import { TranslocoDirective } from '@jsverse/transloco'
import type { Chart } from 'chart.js'
import type { AgentChart } from '@seed/api'
import { ConfigService } from '@seed/services'
import { CHART_LIBRARY } from './chart-library'

// Chart.js takes colors, not theme classes, so the line and text follow the light or dark scheme as the other charts do
const COLORS = {
  light: { line: '#1f78b4', text: '#333333', grid: '#0000001a' },
  dark: { line: '#a6cee3', text: '#ffffff', grid: '#ffffff2b' },
}

/**
 * A value of a property over the cycles it is in, as a line with a point for each cycle, and the values as a table. The
 * chart library is loaded when the first chart is shown, so pages without one do not carry it.
 */
@Component({
  selector: 'seed-agent-chart',
  templateUrl: './agent-chart.component.html',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [DecimalPipe, TranslocoDirective],
})
export class AgentChartComponent implements OnDestroy {
  private _configService = inject(ConfigService)
  private _loadChart = inject(CHART_LIBRARY)
  private _chart: Chart | null = null
  // Which drawing is the latest, so that one that waited for the library does not replace a newer one
  private _drawing = 0

  chart = input.required<AgentChart>()

  private readonly _canvas = viewChild<ElementRef<HTMLCanvasElement>>('canvas')
  private readonly _scheme = toSignal(this._configService.scheme$, { initialValue: 'light' as const })

  constructor() {
    effect(() => {
      void this._draw({ chart: this.chart(), scheme: this._scheme(), canvas: this._canvas()?.nativeElement })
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

    const { line, text, grid } = COLORS[scheme]
    const unit = chart.unit ? ` ${chart.unit}` : ''
    const format = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 })
    this._chart?.destroy()
    this._chart = new Chart(canvas, {
      type: 'line',
      data: {
        labels: chart.points.map((point) => point.cycle),
        datasets: [
          {
            label: chart.field,
            data: chart.points.map((point) => point.value),
            borderColor: line,
            backgroundColor: line,
            pointRadius: 4,
            tension: 0.1,
            // A cycle without a value is a gap, not a drop to zero
            spanGaps: false,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: { callbacks: { label: ({ parsed }) => `${format.format(parsed.y ?? 0)}${unit}` } },
        },
        scales: {
          x: { ticks: { color: text }, grid: { color: grid } },
          y: { ticks: { color: text }, grid: { color: grid }, title: { display: !!chart.unit, text: chart.unit, color: text } },
        },
      },
    })
  }
}
