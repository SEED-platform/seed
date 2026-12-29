import { DOCUMENT, inject, Injectable } from '@angular/core'
import { TranslocoService } from '@jsverse/transloco'
import { firstValueFrom } from 'rxjs'
import type { AgentMeterChart, AgentSource, AgentTurn } from '@seed/api'
import { agentFileBase, UserService } from '@seed/api'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import type { AgentPlotFile, ImageConfiguration } from '../agent-chart'
import { AgentPlotExportService } from '../agent-chart'
import { meterChartLabels, modelConfiguration, monthlyConfiguration } from '../agent-chart/agent-meter-chart.utils'
import type { AgentInline } from '../agent-message/agent-message.utils'
import { parseAgentText } from '../agent-message/agent-message.utils'

export type AgentPrintMessage = AgentTurn & {
  role: 'user' | 'assistant';
  stopped: boolean;
}

// Kept in the page as long as the print dialog may still read it; browsers that do not say when printing ends get this long
const REMOVE_AFTER_MS = 60_000

// Inline because the frame has none of the application's styles; the footer is fixed, which repeats it on every page, and the
// table's footer row keeps the text above it
const STYLE = `
@page { size: auto; margin: 14mm 14mm 10mm; }
* { box-sizing: border-box; }
body { margin: 0; color: #1f2937; font: 10.5pt/1.45 system-ui, Arial, sans-serif; }
h1 { margin: 0 0 2pt; font-size: 16pt; }
.subject { margin: 0 0 12pt; color: #4b5563; font-size: 11pt; }
.frame { width: 100%; border-collapse: collapse; }
.frame > tbody > tr > td, .frame > tfoot > tr > td { padding: 0; }
.footer-space { height: 16mm; }
.footer { position: fixed; bottom: 0; left: 0; right: 0; padding-top: 4pt; border-top: 1px solid #d1d5db; color: #4b5563;
  font-size: 8pt; line-height: 1.35; }
.footer div { overflow-wrap: anywhere; }
.message { margin: 0 0 12pt; }
.role { margin: 0 0 3pt; color: #4b5563; font-size: 8.5pt; font-weight: 600; letter-spacing: .04em; text-transform: uppercase; }
.question { padding: 6pt 9pt; border-radius: 4pt; background: #f3f4f6; break-inside: avoid; }
p { margin: 0 0 6pt; }
ul, ol { margin: 0 0 6pt; padding-left: 18pt; }
code { font-family: ui-monospace, monospace; font-size: 9.5pt; }
sup { color: #4b5563; }
table.data { margin: 0 0 8pt; border-collapse: collapse; font-size: 9pt; }
table.data th, table.data td { padding: 2pt 5pt; border: 1px solid #d1d5db; text-align: left; vertical-align: top; }
table.data th { background: #f3f4f6; }
table.data tr { break-inside: avoid; }
figure { margin: 6pt 0 10pt; break-inside: avoid; }
figure img { display: block; width: 100%; max-width: 170mm; height: auto; border: 1px solid #e5e7eb; }
.sources { margin: 4pt 0 0; padding-left: 0; list-style: none; color: #4b5563; font-size: 9pt; }
.note { color: #4b5563; font-size: 9pt; font-style: italic; }
.error { color: #991b1b; }
`

/**
 * Prints a conversation with the agent, which the browser's print dialog saves as a PDF: each question, each answer with its
 * tables and the sources it cites, and its plots as images, drawn in light colors on white as when they are downloaded. Every
 * page's footer says who printed it, from which page, and when. The model's text is only ever set as text, never as HTML.
 */
@Injectable({ providedIn: 'root' })
export class AgentChatPrintService {
  private _document = inject(DOCUMENT)
  private _plotExport = inject(AgentPlotExportService)
  private _snackBar = inject(SnackBarService)
  private _transloco = inject(TranslocoService)
  private _userService = inject(UserService)

  async print({ messages, subject }: { messages: AgentPrintMessage[]; subject: string }) {
    const urls: string[] = []
    let frame: HTMLIFrameElement | null = null
    try {
      const plots = await Promise.all(messages.map((message) => this._plots({ message, subject })))
      const footer = await this._footer()
      frame = this._document.createElement('iframe')
      frame.setAttribute('aria-hidden', 'true')
      frame.tabIndex = -1
      Object.assign(frame.style, { position: 'fixed', right: '0', bottom: '0', width: '0', height: '0', border: '0' })
      this._document.body.appendChild(frame)
      const view = frame.contentWindow
      const doc = frame.contentDocument
      if (!view || !doc) throw new Error('The print frame has no document')

      // A frame's first document can be replaced when it loads (Firefox), so it is written, which settles it; the title is the
      // name the browser suggests for the PDF file
      doc.open()
      // eslint-disable-next-line @typescript-eslint/no-deprecated
      doc.write('<!DOCTYPE html><html><head><meta charset="utf-8"><title></title></head><body></body></html>')
      doc.close()
      doc.title = agentFileBase([subject, 'agent conversation'])
      doc.documentElement.lang = this._transloco.getActiveLang().replace('_', '-')
      const style = doc.createElement('style')
      style.textContent = STYLE
      doc.head.appendChild(style)
      const images = this._body({ doc, messages, plots, subject, footer, urls })
      // An image that cannot be decoded is printed as its alt text rather than stopping the rest
      await Promise.all(images.map((image) => ('decode' in image ? image.decode().catch(() => undefined) : undefined)))

      const printed = frame
      const remove = () => {
        printed.remove()
        for (const url of urls) URL.revokeObjectURL(url)
      }
      view.addEventListener('afterprint', () => setTimeout(remove), { once: true })
      setTimeout(remove, REMOVE_AFTER_MS)
      view.focus()
      view.print()
    } catch {
      frame?.remove()
      for (const url of urls) URL.revokeObjectURL(url)
      this._snackBar.alert(this._transloco.translate('The conversation could not be printed'))
    }
  }

  private async _plots({ message, subject }: { message: AgentPrintMessage; subject: string }): Promise<AgentPlotFile[]> {
    const files = await Promise.all([
      ...message.charts.map((chart) => this._plotExport.chartFile({ chart, subject }).then((file) => [file])),
      ...message.distributions.map((distribution) => this._plotExport.distributionFile({ distribution, subject }).then((file) => [file])),
      ...message.meterCharts.map((chart) => this._meterFiles({ chart, subject })),
    ])
    return files.flat()
  }

  // A property's meter data: the months by fuel, and, when there are models, the change-point models
  private async _meterFiles({ chart, subject }: { chart: AgentMeterChart; subject: string }): Promise<AgentPlotFile[]> {
    const translate = (key: string) => this._transloco.translate(key)
    const labels = meterChartLabels(translate)
    const images = [
      {
        config: monthlyConfiguration({ chart, scheme: 'light', labels }) as unknown as ImageConfiguration,
        title: translate('Metered energy by month'),
        filename: `${agentFileBase([subject, 'meter data by month'])}.png`,
      },
    ]
    if (chart.models.length) {
      images.push({
        config: modelConfiguration({ chart, scheme: 'light', labels }) as unknown as ImageConfiguration,
        title: translate('Change-point models: average daily use against outdoor temperature'),
        filename: `${agentFileBase([subject, 'change-point models'])}.png`,
      })
    }
    return Promise.all(images.map((image) => this._plotExport.imageFile({ ...image, subtitle: subject })))
  }

  // The lines of the footer: who printed it, the page it was printed from, and when
  private async _footer(): Promise<string[]> {
    const user = await firstValueFrom(this._userService.currentUser$)
    const name = [user.first_name, user.last_name].filter(Boolean).join(' ')
    const who = name ? `${name} (${user.email})` : user.email || user.username
    const when = new Date().toLocaleString(this._transloco.getActiveLang().replace('_', '-'), {
      dateStyle: 'long',
      timeStyle: 'long',
    })
    return [
      this._transloco.translate('Printed by {{user}} on {{date}}', { user: who, date: when }),
      this._document.location.href,
    ]
  }

  // Builds the page in `doc`, and returns its images, which are loaded before it is printed
  private _body({
    doc,
    messages,
    plots,
    subject,
    footer,
    urls,
  }: {
    doc: Document;
    messages: AgentPrintMessage[];
    plots: AgentPlotFile[][];
    subject: string;
    footer: string[];
    urls: string[];
  }): HTMLImageElement[] {
    const t = (key: string, params?: Record<string, unknown>) => this._transloco.translate(key, params)
    const element = <K extends keyof HTMLElementTagNameMap>(tag: K, text?: string, className?: string): HTMLElementTagNameMap[K] => {
      const node = doc.createElement(tag)
      if (text !== undefined) node.textContent = text
      if (className) node.className = className
      return node
    }
    const inlines = (parent: HTMLElement, parts: AgentInline[]) => {
      for (const part of parts) {
        if (part.type === 'bold') parent.appendChild(element('strong', part.text))
        else if (part.type === 'code') parent.appendChild(element('code', part.text))
        else if (part.type === 'citation') parent.appendChild(element('sup', `[${part.n}]`))
        else parent.appendChild(doc.createTextNode(part.text))
      }
      return parent
    }
    const images: HTMLImageElement[] = []

    const frame = element('table', undefined, 'frame')
    const content = element('td')
    frame.appendChild(element('tbody')).appendChild(element('tr')).appendChild(content)
    frame.appendChild(element('tfoot')).appendChild(element('tr')).appendChild(element('td')).appendChild(element('div', undefined, 'footer-space'))

    content.appendChild(element('h1', t('SEED Agent conversation')))
    if (subject) content.appendChild(element('p', subject, 'subject'))

    for (const [index, message] of messages.entries()) {
      const section = content.appendChild(element('section', undefined, 'message'))
      if (message.role === 'user') {
        section.appendChild(element('p', t('Question'), 'role'))
        section.appendChild(element('div', message.text, 'question'))
        continue
      }
      section.appendChild(element('p', t('Answer'), 'role'))
      for (const block of parseAgentText(message.text)) {
        if (block.type === 'paragraph') {
          section.appendChild(inlines(element('p'), block.inlines))
        } else if (block.type === 'bullets' || block.type === 'numbers') {
          const list = section.appendChild(element(block.type === 'bullets' ? 'ul' : 'ol'))
          for (const item of block.items) list.appendChild(inlines(element('li'), item))
        } else {
          const table = section.appendChild(element('table', undefined, 'data'))
          const head = table.appendChild(element('thead')).appendChild(element('tr'))
          for (const cell of block.header) head.appendChild(inlines(element('th'), cell))
          const body = table.appendChild(element('tbody'))
          for (const row of block.rows) {
            const line = body.appendChild(element('tr'))
            for (const cell of row) line.appendChild(inlines(element('td'), cell))
          }
        }
      }
      for (const plot of plots[index]) {
        const url = URL.createObjectURL(plot.blob)
        urls.push(url)
        const image = element('img')
        image.src = url
        image.alt = plot.title ?? plot.filename.replace(/\.png$/, '')
        images.push(image)
        section.appendChild(element('figure')).appendChild(image)
      }
      if (message.sources.length) {
        section.appendChild(element('p', t('Sources'), 'role'))
        const list = section.appendChild(element('ul', undefined, 'sources'))
        for (const source of message.sources) list.appendChild(element('li', this._sourceText(source)))
      }
      if (message.error) section.appendChild(element('p', message.error, 'note error'))
      if (message.stopped) section.appendChild(element('p', t('Stopped'), 'note'))
    }

    doc.body.appendChild(frame)
    const foot = doc.body.appendChild(element('footer', undefined, 'footer'))
    for (const line of footer) foot.appendChild(element('div', line))
    return images
  }

  private _sourceText(source: AgentSource): string {
    const title = source.kind === 'property' ? this._transloco.translate('Property record') : source.title
    const page = typeof source.page === 'number' ? `, ${this._transloco.translate('Page {{page}}', { page: source.page })}` : ''
    return `[${source.n}] ${title}${page}`
  }
}
