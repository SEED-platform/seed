import type { ChartConfiguration } from 'chart.js'
import type { AgentChart, CurrentUser } from '@seed/api'
import { agentFileBase } from '@seed/api'
import { neutralizeCsvFormula } from '@seed/utils'

export type AgentChartScheme = 'dark' | 'light'

// Who was signed in to SEED, by name and email, for the footer of what is saved or printed
export const signedInUser = (user: CurrentUser): string => {
  const name = [user.first_name, user.last_name].filter(Boolean).join(' ')
  return name ? `${name} (${user.email})` : user.email || user.username
}

// When something is saved or printed, in the language of the page, with the time zone
export const savedAt = (lang: string, date = new Date()): string => {
  return date.toLocaleString(lang.replace('_', '-'), { dateStyle: 'long', timeStyle: 'long' })
}

// What an image is drawn from. Some of the agent's charts are bars or points, not lines, but Chart.js draws each by the type in
// its configuration; its types cannot take a union of chart types
export type ImageConfiguration = ChartConfiguration<'line', unknown[]>

// Chart.js takes colors, not theme classes, so the line and text follow the light or dark scheme as the other charts do
export const CHART_COLORS: Record<AgentChartScheme, { line: string; text: string; grid: string }> = {
  light: { line: '#1f78b4', text: '#333333', grid: '#0000001a' },
  dark: { line: '#a6cee3', text: '#ffffff', grid: '#ffffff2b' },
}

// What the names of a chart's files start as: the property it is of (if any), the field, and what it shows
export const chartFileBase = ({ chart, subject }: { chart: AgentChart; subject: string }): string => {
  return agentFileBase([subject, chart.field, 'by cycle'])
}

/**
 * The values of a chart as the rows of a file: a row for each cycle, with no value where the property has none. The names
 * are the organization's data, so none runs as a formula in a spreadsheet.
 */
export const chartRows = ({ chart, labels }: { chart: AgentChart; labels: { cycle: string } }): (string | number)[][] => {
  const header = chart.unit ? `${chart.field} (${chart.unit})` : chart.field
  return [[labels.cycle, neutralizeCsvFormula(header)], ...chart.points.map((point) => [neutralizeCsvFormula(point.cycle), point.value ?? ''])]
}

/**
 * What a chart of a value over the cycles draws: a line with a point for each cycle
 */
export const chartConfiguration = ({ chart, scheme }: { chart: AgentChart; scheme: AgentChartScheme }): ChartConfiguration<'line'> => {
  const { line, text, grid } = CHART_COLORS[scheme]
  const unit = chart.unit ? ` ${chart.unit}` : ''
  const format = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 })
  return {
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
  }
}
