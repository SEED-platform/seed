import type { LabelColor } from '@seed/api'

const LABEL_COLORS: Record<LabelColor, string> = {
  red: '#b91c1c',
  orange: '#fb923c',
  gray: '#57534e',
  green: '#15803d',
  blue: '#1d4ed8',
  'light blue': '#0891b2',
  white: '#e5e7eb',
}

// A label's background color, for where the label component's classes can't be used (e.g., in grid cells)
export const labelColor = (color: string): string => LABEL_COLORS[color as LabelColor] ?? LABEL_COLORS.gray
