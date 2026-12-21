import type { AgentDistribution } from '@seed/api'
import { DISTRIBUTION_COLORS, distributionDatasets, histogramPoints, topDensity } from './agent-distribution.utils'

const labels = { curve: 'Data Explorer', buildings: 'Your buildings', median: 'Median of your buildings' }

const distribution: AgentDistribution = {
  title: 'Office',
  metric: 'Site EUI',
  unit: 'kBtu/ft²/year',
  x: [20, 40, 60, 80],
  density: [0.01, 0.03, 0.02, 0.005],
  percentiles: { 5: 25, 25: 38, 50: 47, 75: 60, 95: 100 },
  benchmark: {
    type: 'Office',
    level: 'subcategory',
    size: 'All',
    age: 'All',
    sample: '10,000-49,999',
    year: 2023,
    source: 'ENERGY STAR Data Explorer',
    relaxed: [],
    compared_with: 'Office buildings',
  },
  marker: null,
  histogram: null,
  buildings: null,
}

const draw = (changes: Partial<AgentDistribution>) =>
  distributionDatasets({ distribution: { ...distribution, ...changes }, labels, colors: DISTRIBUTION_COLORS.light })

describe('histogramPoints', () => {
  it('outlines the bars from the floor to the floor, so the area under them can be filled', () => {
    expect(histogramPoints({ edges: [0, 10, 20], density: [0.02, 0.01], above: 0 })).toEqual([
      { x: 0, y: 0 },
      { x: 0, y: 0.02 },
      { x: 10, y: 0.02 },
      { x: 10, y: 0.01 },
      { x: 20, y: 0.01 },
      { x: 20, y: 0 },
    ])
  })
})

describe('distributionDatasets', () => {
  it("draws only the data's curve, as an area, when there is nothing of the user's to show", () => {
    const datasets = draw({})

    expect(datasets).toHaveLength(1)
    expect(datasets[0]).toEqual(
      expect.objectContaining({ label: 'Data Explorer', fill: 'origin', data: [{ x: 20, y: 0.01 }, { x: 40, y: 0.03 }, { x: 60, y: 0.02 }, { x: 80, y: 0.005 }] }),
    )
  })

  it('draws a line where a property is, from the floor to above the top of the curve', () => {
    const datasets = draw({ marker: { name: 'This property', value: 48.8, percentile: 56 } })

    expect(datasets.map((dataset) => dataset.label)).toEqual(['Data Explorer', 'This property'])
    const [floor, top] = datasets[1].data
    expect(floor).toEqual({ x: 48.8, y: 0 })
    expect(top.x).toBe(48.8)
    expect(top.y).toBeGreaterThan(0.03)
  })

  it('draws the buildings of an inventory as bars against the curve, and a line at their median', () => {
    const datasets = draw({
      histogram: { edges: [0, 50, 100], density: [0.04, 0.01], above: 2 },
      buildings: { count: 10, median: 55, above_median: 0.6 },
    })

    expect(datasets.map((dataset) => dataset.label)).toEqual(['Data Explorer', 'Your buildings', 'Median of your buildings'])
    expect(datasets[2].data.map((point) => point.x)).toEqual([55, 55])
    // a line stands as high as the highest of the curve and the bars
    expect(datasets[2].data[1].y).toBeGreaterThan(0.04)
  })

  it('draws the lines over the area, and gives only them a point to read', () => {
    const datasets = draw({ marker: { name: 'This property', value: 48.8, percentile: 56 } })

    expect(Array.isArray(datasets[0].pointRadius)).toBe(false)
    expect(datasets[1].pointRadius).toEqual([0, 5])
  })
})

describe('topDensity', () => {
  it('is the highest of the curve and the bars', () => {
    expect(topDensity(distribution)).toBe(0.03)
    expect(topDensity({ ...distribution, histogram: { edges: [0, 1], density: [0.5], above: 0 } })).toBe(0.5)
  })
})
