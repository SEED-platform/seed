import { inject, Injectable } from '@angular/core'
import { TranslocoService } from '@jsverse/transloco'
import type { ChartConfiguration, Plugin } from 'chart.js'
import type { AgentChart, AgentDistribution } from '@seed/api'
import { uniqueFilenames } from '@seed/api'
import { createZip, downloadBlob } from '@seed/utils'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { chartConfiguration, chartFileBase } from './agent-chart.utils'
import { distributionConfiguration, distributionFileBase, distributionLabels } from './agent-distribution.utils'
import { CHART_LIBRARY } from './chart-library'

export type AgentPlotFile = {
  filename: string;
  blob: Blob;
  // What the image shows, e.g., for its alt text
  title?: string;
}

export type AgentPlots = {
  charts: AgentChart[];
  distributions: AgentDistribution[];
}

// What an image is drawn from. Some of the agent's charts are bars or points, not lines, but Chart.js draws each by the type in
// its configuration; its types cannot take a union of chart types
export type ImageConfiguration = ChartConfiguration<'line', unknown[]>

// The size of an image in CSS pixels, drawn at twice that, for a file that reads well in a report or a slide
const IMAGE = { width: 1000, height: 560, scale: 2 }
const IMAGE_TEXT = '#333333'

// A chart is drawn on nothing, which a viewer shows as black or white; an image of one is drawn on white
const WHITE_BACKGROUND: Plugin = {
  id: 'agentWhiteBackground',
  beforeDraw: ({ ctx, width, height }) => {
    ctx.save()
    ctx.fillStyle = '#ffffff'
    ctx.fillRect(0, 0, width, height)
    ctx.restore()
  },
}

const canvasBlob = (canvas: HTMLCanvasElement): Promise<Blob> => {
  return new Promise((resolve, reject) => {
    canvas.toBlob((blob) => {
      if (blob) {
        resolve(blob)
      } else {
        reject(new Error('The canvas has no image'))
      }
    }, 'image/png')
  })
}

/**
 * Saves the agent's plots as PNG images, one at a time or all those of an answer in a zip file. An image is drawn again,
 * off screen, in the light colors on white with a title, so it reads the same wherever it is used, whatever the theme of the
 * page. Files are named for what is in them: the property (when it is one), the field or metric, and what it shows.
 */
@Injectable({ providedIn: 'root' })
export class AgentPlotExportService {
  private _loadChart = inject(CHART_LIBRARY)
  private _snackBar = inject(SnackBarService)
  private _transloco = inject(TranslocoService)

  async chartFile({ chart, subject }: { chart: AgentChart; subject: string }): Promise<AgentPlotFile> {
    const title = this._transloco.translate('{{field}} by cycle', { field: chart.field })
    const blob = await this._image({ config: chartConfiguration({ chart, scheme: 'light' }), title, subtitle: subject })
    return { filename: `${chartFileBase({ chart, subject })}.png`, blob, title }
  }

  async distributionFile({ distribution, subject }: { distribution: AgentDistribution; subject: string }): Promise<AgentPlotFile> {
    const { benchmark, metric } = distribution
    const translate = (key: string, params?: Record<string, unknown>) => this._transloco.translate(key, params)
    const title = translate('{{metric}} among {{buildings}}', { metric, buildings: benchmark.compared_with })
    const subtitle = benchmark.year
      ? translate('{{source}}, {{year}}: {{sample}} buildings', { source: benchmark.source, year: benchmark.year, sample: benchmark.sample })
      : translate('{{source}}: {{sample}} buildings', { source: benchmark.source, sample: benchmark.sample })
    const config = distributionConfiguration({ distribution, scheme: 'light', labels: distributionLabels(translate) })
    return { filename: `${distributionFileBase({ distribution, subject })}.png`, blob: await this._image({ config, title, subtitle }), title }
  }

  /**
   * An image of any of the agent's charts, with a title and a subtitle
   */
  async imageFile({ config, title, subtitle, filename }: { config: ImageConfiguration; title: string; subtitle: string; filename: string }): Promise<AgentPlotFile> {
    return { filename, blob: await this._image({ config, title, subtitle }), title }
  }

  async downloadChart({ chart, subject }: { chart: AgentChart; subject: string }) {
    await this._save(async () => {
      const file = await this.chartFile({ chart, subject })
      downloadBlob(file.blob, file.filename)
    })
  }

  async downloadDistribution({ distribution, subject }: { distribution: AgentDistribution; subject: string }) {
    await this._save(async () => {
      const file = await this.distributionFile({ distribution, subject })
      downloadBlob(file.blob, file.filename)
    })
  }

  /**
   * Saves all the plots of an answer as the images of a zip file named `zipBase`.zip
   */
  async downloadAll({ plots, subject, zipBase }: { plots: AgentPlots; subject: string; zipBase: string }) {
    await this._save(async () => {
      const files = await Promise.all([
        ...plots.charts.map((chart) => this.chartFile({ chart, subject })),
        ...plots.distributions.map((distribution) => this.distributionFile({ distribution, subject })),
      ])
      const names = uniqueFilenames(files.map(({ filename }) => filename))
      const entries = await Promise.all(
        files.map(async ({ blob }, index) => ({ name: names[index], data: new Uint8Array(await blob.arrayBuffer()) })),
      )
      downloadBlob(createZip({ entries }), `${zipBase}.zip`)
    })
  }

  private async _image({
    config,
    title,
    subtitle,
  }: {
    config: ImageConfiguration;
    title: string;
    subtitle: string;
  }): Promise<Blob> {
    const Chart = await this._loadChart()
    const canvas = document.createElement('canvas')
    canvas.width = IMAGE.width
    canvas.height = IMAGE.height
    const chart = new Chart(canvas, {
      ...config,
      options: {
        ...config.options,
        responsive: false,
        maintainAspectRatio: false,
        animation: false,
        devicePixelRatio: IMAGE.scale,
        // So that nothing, such as the label of the last tick, which is as wide as its text, is at the edge of the image
        layout: { padding: { top: 16, right: 60, bottom: 16, left: 24 } },
        plugins: {
          ...config.options?.plugins,
          title: { display: true, text: title, color: IMAGE_TEXT, font: { size: 18 } },
          subtitle: { display: !!subtitle, text: subtitle, color: IMAGE_TEXT, font: { size: 13 }, padding: { bottom: 20 } },
        },
      },
      plugins: [WHITE_BACKGROUND],
    })
    try {
      return await canvasBlob(canvas)
    } finally {
      chart.destroy()
    }
  }

  // A file that could not be made is told to the user, who would otherwise wait for a download that never comes
  private async _save(task: () => Promise<void>) {
    try {
      await task()
    } catch {
      this._snackBar.alert(this._transloco.translate('The plot could not be downloaded'))
    }
  }
}
