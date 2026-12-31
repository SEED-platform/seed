import { DOCUMENT, inject, Injectable } from '@angular/core'
import { TranslocoService } from '@jsverse/transloco'
import type { Plugin } from 'chart.js'
import { firstValueFrom } from 'rxjs'
import type { AgentChart, AgentDistribution } from '@seed/api'
import { uniqueFilenames, UserService } from '@seed/api'
import { createZip, downloadBlob } from '@seed/utils'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import type { ImageConfiguration } from './agent-chart.utils'
import { chartConfiguration, chartFileBase, savedAt, signedInUser } from './agent-chart.utils'
import { distributionConfiguration, distributionFileBase, distributionLabels } from './agent-distribution.utils'
import { CHART_LIBRARY } from './chart-library'

export type AgentPlotFile = {
  filename: string;
  blob: Blob;
  // What the image shows, e.g., for its alt text
  title?: string;
}

// An image drawn from a configuration the caller makes, such as each plot of a property's meter data
export type AgentImage = {
  config: ImageConfiguration;
  title: string;
  subtitle: string;
  filename: string;
}

export type AgentPlots = {
  charts: AgentChart[];
  distributions: AgentDistribution[];
  images: AgentImage[];
}

export type { ImageConfiguration } from './agent-chart.utils'

// The size of an image in CSS pixels, drawn at twice that, for a file that reads well in a report or a slide
const IMAGE = { width: 1000, height: 560, scale: 2 }
const IMAGE_TEXT = '#333333'
const FOOTER = { text: '#555555', size: 11, lineHeight: 15, margin: 24 }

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

// Who made the image, when, and from which page, in small type at the foot of the image. A line too long for the image, such
// as a long address, is cut short with an ellipsis
const footer = (lines: string[]): Plugin => ({
  id: 'agentFooter',
  afterDraw: ({ ctx, width, height }) => {
    ctx.save()
    ctx.fillStyle = FOOTER.text
    ctx.font = `${FOOTER.size}px system-ui, Arial, sans-serif`
    ctx.textBaseline = 'bottom'
    const room = width - 2 * FOOTER.margin
    for (const [index, line] of lines.entries()) {
      let text = line
      while (text.length > 1 && ctx.measureText(text).width > room) text = `${text.slice(0, -2)}…`
      ctx.fillText(text, FOOTER.margin, height - 8 - (lines.length - 1 - index) * FOOTER.lineHeight)
    }
    ctx.restore()
  },
})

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
 * page. Files are named for what is in them: the property (when it is one), the field or metric, and what it shows. Each
 * image says at its foot when it was made, by whom (as signed in to SEED, with their email), and the address of the page.
 */
@Injectable({ providedIn: 'root' })
export class AgentPlotExportService {
  private _document = inject(DOCUMENT)
  private _loadChart = inject(CHART_LIBRARY)
  private _snackBar = inject(SnackBarService)
  private _transloco = inject(TranslocoService)
  private _userService = inject(UserService)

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
  async imageFile({ config, title, subtitle, filename }: AgentImage): Promise<AgentPlotFile> {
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

  async downloadImage(image: AgentImage) {
    await this._save(async () => {
      const file = await this.imageFile(image)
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
        ...plots.images.map((image) => this.imageFile(image)),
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
    const lines = await this._footer()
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
        // The bottom leaves room for the footer
        layout: { padding: { top: 16, right: 60, bottom: 16 + lines.length * FOOTER.lineHeight, left: 24 } },
        plugins: {
          ...config.options?.plugins,
          title: { display: true, text: title, color: IMAGE_TEXT, font: { size: 18 } },
          subtitle: { display: !!subtitle, text: subtitle, color: IMAGE_TEXT, font: { size: 13 }, padding: { bottom: 20 } },
        },
      },
      plugins: [WHITE_BACKGROUND, footer(lines)],
    })
    try {
      return await canvasBlob(canvas)
    } finally {
      chart.destroy()
    }
  }

  // The lines at the foot of an image: when it was made and by whom, and the page it was made from
  private async _footer(): Promise<string[]> {
    const user = signedInUser(await firstValueFrom(this._userService.currentUser$))
    const date = savedAt(this._transloco.getActiveLang())
    return [this._transloco.translate('Generated by {{user}} on {{date}}', { user, date }), this._document.location.href]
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
