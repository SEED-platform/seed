import type { ChartDataset } from 'chart.js'
import type { AgentDistribution, AgentDistributionHistogram } from '@seed/api'

export type DistributionPoint = { x: number; y: number }

// Chart.js takes colors, not theme classes, so these follow the light or dark scheme as the other charts do
export type DistributionColors = { curve: string; fill: string; marker: string; bars: string; text: string; grid: string }
export const DISTRIBUTION_COLORS: Record<'light' | 'dark', DistributionColors> = {
  light: { curve: '#1f78b4', fill: '#1f78b433', marker: '#e31a1c', bars: '#33a02c80', text: '#333333', grid: '#0000001a' },
  dark: { curve: '#a6cee3', fill: '#a6cee333', marker: '#fb9a99', bars: '#b2df8a80', text: '#ffffff', grid: '#ffffff2b' },
}

export type DistributionLabels = { curve: string; buildings: string; median: string }

export const PERCENTS = ['5', '25', '50', '75', '95'] as const

/**
 * The bins of a histogram as the outline of its bars, so it is drawn as a line with an area under it
 */
export const histogramPoints = (histogram: AgentDistributionHistogram): DistributionPoint[] => {
  const points: DistributionPoint[] = []
  for (const [index, density] of histogram.density.entries()) {
    points.push({ x: histogram.edges[index], y: density }, { x: histogram.edges[index + 1], y: density })
  }
  return [{ x: histogram.edges[0], y: 0 }, ...points, { x: histogram.edges[histogram.edges.length - 1], y: 0 }]
}

// The most any of the drawn densities reaches, so a line for a building or a median stands as high as the chart
export const topDensity = (distribution: AgentDistribution): number => {
  return Math.max(0, ...distribution.density, ...(distribution.histogram?.density ?? []))
}

/**
 * What a distribution draws: the data's curve, and the buildings against it: a vertical line where a property is, or the
 * bars of an inventory's buildings and a line at their median. Where a building is among the percentiles of the data is the
 * point of the chart, so it is drawn last, over the area.
 */
export const distributionDatasets = ({
  distribution,
  labels,
  colors,
}: {
  distribution: AgentDistribution;
  labels: DistributionLabels;
  colors: DistributionColors;
}): ChartDataset<'line', DistributionPoint[]>[] => {
  const top = topDensity(distribution) * 1.08
  const line = (x: number): DistributionPoint[] => [
    { x, y: 0 },
    { x, y: top },
  ]
  const datasets: ChartDataset<'line', DistributionPoint[]>[] = [
    {
      label: labels.curve,
      data: distribution.x.map((x, index) => ({ x, y: distribution.density[index] })),
      borderColor: colors.curve,
      backgroundColor: colors.fill,
      fill: 'origin',
      pointRadius: 0,
      tension: 0.25,
    },
  ]
  if (distribution.histogram) {
    datasets.push({
      label: labels.buildings,
      data: histogramPoints(distribution.histogram),
      borderColor: colors.bars,
      backgroundColor: colors.bars,
      fill: 'origin',
      pointRadius: 0,
      borderWidth: 1,
    })
  }
  if (distribution.buildings) {
    datasets.push({
      label: labels.median,
      data: line(distribution.buildings.median),
      borderColor: colors.marker,
      borderDash: [6, 4],
      pointRadius: [0, 4],
    })
  }
  if (distribution.marker) {
    datasets.push({
      label: distribution.marker.name,
      data: line(distribution.marker.value),
      borderColor: colors.marker,
      backgroundColor: colors.marker,
      borderWidth: 2,
      pointRadius: [0, 5],
    })
  }
  return datasets
}
