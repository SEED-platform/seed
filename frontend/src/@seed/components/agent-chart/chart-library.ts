import { InjectionToken } from '@angular/core'
import type { Chart } from 'chart.js'

/**
 * Loads the chart library when a chart is first drawn, so that pages without one do not carry it. Specs give a fake, as
 * jsdom has no canvas to draw on.
 */
export const CHART_LIBRARY = new InjectionToken<() => Promise<typeof Chart>>('CHART_LIBRARY', {
  providedIn: 'root',
  factory: () => async () => (await import('chart.js/auto')).Chart,
})
