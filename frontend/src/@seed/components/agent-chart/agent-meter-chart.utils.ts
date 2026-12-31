import type { ChartConfiguration } from 'chart.js'
import type { AgentChangePointModel, AgentMeterChart } from '@seed/api'
import { agentFileBase } from '@seed/api'
import { neutralizeCsvFormula } from '@seed/utils'
import type { AgentChartScheme, ImageConfiguration } from './agent-chart.utils'
import { CHART_COLORS } from './agent-chart.utils'

// A color for each fuel, told apart by lightness as well as hue, in the light and the dark scheme
const FUEL_COLORS: Record<AgentChartScheme, string[]> = {
  light: ['#1f78b4', '#e66101', '#33a02c', '#6a3d9a', '#b15928', '#5e3c99'],
  dark: ['#a6cee3', '#fdb863', '#b2df8a', '#cab2d6', '#ffff99', '#b2abd2'],
}
const TEMPERATURE_COLORS: Record<AgentChartScheme, string> = { light: '#c51b7d', dark: '#f1b6da' }

export type AgentMeterChartLabels = {
  month: string;
  partial: string;
  temperature: string;
  dailyUse: string;
}

// The words of the charts and their CSV file, in the language of the page
export const meterChartLabels = (translate: (key: string) => string): AgentMeterChartLabels => ({
  month: translate('Month'),
  partial: translate('Partial month of readings'),
  temperature: translate('Outdoor temperature'),
  dailyUse: translate('kBtu/day'),
})

// A model's fuel, and its year when there is one model for each year
export const modelName = (model: AgentChangePointModel): string => (model.year == null ? model.fuel : `${model.fuel} ${model.year}`)

export const fuelColor = ({ fuels, fuel, scheme }: { fuels: string[]; fuel: string; scheme: AgentChartScheme }): string => {
  const colors = FUEL_COLORS[scheme]
  return colors[Math.max(fuels.indexOf(fuel), 0) % colors.length]
}

/**
 * The energy of each month as bars stacked by fuel, with the mean outdoor temperature of the month as a line on its own axis
 */
export const monthlyConfiguration = ({
  chart,
  scheme,
  labels,
}: {
  chart: AgentMeterChart;
  scheme: AgentChartScheme;
  labels: AgentMeterChartLabels;
}): ChartConfiguration<'bar' | 'line'> => {
  const { text, grid } = CHART_COLORS[scheme]
  const format = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 })
  const hasTemperature = chart.months.some((month) => month.temperature !== null)
  const bars = chart.fuels.map((fuel) => {
    const color = fuelColor({ fuels: chart.fuels, fuel, scheme })
    return {
      type: 'bar' as const,
      label: fuel,
      data: chart.months.map((month) => month.values[fuel] ?? null),
      backgroundColor: color,
      borderColor: color,
      stack: 'energy',
      yAxisID: 'y',
      order: 2,
    }
  })
  const temperature = {
    type: 'line' as const,
    label: labels.temperature,
    data: chart.months.map((month) => month.temperature),
    borderColor: TEMPERATURE_COLORS[scheme],
    backgroundColor: TEMPERATURE_COLORS[scheme],
    pointRadius: 2,
    tension: 0.2,
    spanGaps: false,
    yAxisID: 'temperature',
    order: 1,
  }
  return {
    type: 'bar',
    data: {
      labels: chart.months.map((month) => month.label),
      datasets: hasTemperature ? [...bars, temperature] : bars,
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: 'index', intersect: false },
      plugins: {
        legend: { labels: { color: text } },
        tooltip: {
          callbacks: {
            label: ({ dataset, parsed }) => {
              const unit = dataset.yAxisID === 'temperature' ? chart.temperature_unit : chart.unit
              return `${dataset.label}: ${format.format(parsed.y ?? 0)} ${unit}`
            },
            footer: (items) => (items.length && chart.months[items[0].dataIndex]?.partial ? labels.partial : ''),
          },
        },
      },
      scales: {
        x: { stacked: true, ticks: { color: text }, grid: { color: grid } },
        y: { stacked: true, ticks: { color: text }, grid: { color: grid }, title: { display: true, text: chart.unit, color: text } },
        temperature: {
          display: hasTemperature,
          position: 'right',
          ticks: { color: text },
          grid: { drawOnChartArea: false },
          title: { display: true, text: chart.temperature_unit, color: text },
        },
      },
    },
  }
}

/**
 * Each fuel's average daily use in the months a model was fitted to, against the month's mean outdoor temperature, as points,
 * with the fitted model as a line through its change points
 */
export const modelConfiguration = ({
  chart,
  scheme,
  labels,
}: {
  chart: AgentMeterChart;
  scheme: AgentChartScheme;
  labels: AgentMeterChartLabels;
}): ChartConfiguration<'scatter'> => {
  const { text, grid } = CHART_COLORS[scheme]
  const format = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 })
  const datasets = chart.models.flatMap((model, index) => {
    // A model of each year has a color of its own, so the years can be told apart
    const color
      = model.year == null
        ? fuelColor({ fuels: chart.fuels, fuel: model.fuel, scheme })
        : FUEL_COLORS[scheme][index % FUEL_COLORS[scheme].length]
    const name = modelName(model)
    return [
      {
        label: name,
        data: model.points.map((point) => ({ x: point.temperature, y: point.value })),
        backgroundColor: color,
        borderColor: color,
        pointRadius: 4,
      },
      {
        label: `${name} (${model.kind})`,
        data: model.line.map((point) => ({ x: point.temperature, y: point.value })),
        borderColor: color,
        backgroundColor: color,
        showLine: true,
        pointRadius: 0,
        borderWidth: 2,
      },
    ]
  })
  return {
    type: 'scatter',
    data: { datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { labels: { color: text } },
        tooltip: {
          callbacks: {
            label: ({ dataset, parsed }) =>
              `${dataset.label}: ${format.format(parsed.x ?? 0)} ${chart.temperature_unit}, ${format.format(parsed.y ?? 0)} ${labels.dailyUse}`,
          },
        },
      },
      scales: {
        x: {
          type: 'linear',
          ticks: { color: text },
          grid: { color: grid },
          title: { display: true, text: chart.temperature_unit, color: text },
        },
        y: { ticks: { color: text }, grid: { color: grid }, title: { display: true, text: labels.dailyUse, color: text } },
      },
    },
  }
}

/**
 * The months as the rows of a file: the month, whether its readings are partial, its temperature, and each fuel's energy.
 * The fuel names are the organization's data, so none runs as a formula in a spreadsheet.
 */
export const meterRows = ({ chart, labels }: { chart: AgentMeterChart; labels: AgentMeterChartLabels }): (string | number)[][] => {
  const header = [
    labels.month,
    labels.partial,
    `${labels.temperature} (${chart.temperature_unit})`,
    ...chart.fuels.map((fuel) => neutralizeCsvFormula(`${fuel} (${chart.unit})`)),
  ]
  const rows = chart.months.map((month) => [
    month.month,
    month.partial ? 'yes' : '',
    month.temperature ?? '',
    ...chart.fuels.map((fuel) => month.values[fuel] ?? ''),
  ])
  return [header, ...rows]
}

// The change point(s) of a model, for its row in the table
export const changePoints = (model: AgentChangePointModel): number[] => {
  return [model.heating_change_point, model.cooling_change_point].filter((point): point is number => point !== null)
}

// The plots of a property's meter data: the months by fuel, and the change-point models when there are any
export type AgentMeterPlot = 'monthly' | 'models'

export type AgentMeterImage = {
  plot: AgentMeterPlot;
  config: ImageConfiguration;
  title: string;
  subtitle: string;
  filename: string;
}

/**
 * What each plot of a meter chart is drawn from as an image, in the light colors, with its title and the name of its file.
 * The monthly plot is bars and a line, and the models are points and lines; Chart.js draws each by the types in its
 * configuration, which its types cannot say of one image
 */
export const meterImages = ({
  chart,
  subject,
  translate,
}: {
  chart: AgentMeterChart;
  subject: string;
  translate: (key: string) => string;
}): AgentMeterImage[] => {
  const labels = meterChartLabels(translate)
  const images: AgentMeterImage[] = [
    {
      plot: 'monthly',
      config: monthlyConfiguration({ chart, scheme: 'light', labels }) as unknown as ImageConfiguration,
      title: translate('Metered energy by month'),
      subtitle: subject,
      filename: `${agentFileBase([subject, 'meter data by month'])}.png`,
    },
  ]
  if (chart.models.length) {
    images.push({
      plot: 'models',
      config: modelConfiguration({ chart, scheme: 'light', labels }) as unknown as ImageConfiguration,
      title: translate('Change-point models: average daily use against outdoor temperature'),
      subtitle: subject,
      filename: `${agentFileBase([subject, 'change-point models'])}.png`,
    })
  }
  return images
}
