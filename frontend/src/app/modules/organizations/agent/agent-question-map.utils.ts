import type { AgentMapQuestion, AgentQuestionScopeName, AgentQuestionState } from '@seed/api'

// The labels are keys, which the template translates
export const QUESTION_SCOPES: Record<AgentQuestionScopeName, { label: string; description: string }> = {
  inventory: {
    label: 'Portfolio questions',
    description: 'Find buildings across the whole inventory, or report on a field by access level.',
  },
  property: {
    label: 'Building questions',
    description: 'Answered about one building, from its record, documents and files.',
  },
}

export const QUESTION_STATE_LABELS: Record<AgentQuestionState, string> = {
  available: 'Available',
  needs_data: 'Needs more data',
  planned: 'Not built yet',
}

// The state is always spelled out too, so it isn't conveyed by color alone
export const QUESTION_STATE_CLASSES: Record<AgentQuestionState, string> = {
  available: 'bg-green-100 text-green-900 dark:bg-green-900 dark:text-green-100',
  needs_data: 'bg-amber-100 text-amber-900 dark:bg-amber-900 dark:text-amber-100',
  planned: 'bg-gray-100 text-gray-900 dark:bg-gray-700 dark:text-gray-100',
}

const INTENT_LABELS: Record<string, string> = {
  filter: 'Filter',
  search: 'Search',
  report: 'Report',
  record: 'Record',
  documents: 'Documents',
  chart: 'Chart',
  benchmark: 'Benchmark',
  advice: 'Advice',
  reference: 'Reference',
}

const DATA_LABELS: Record<string, string> = {
  meters: 'Meter readings',
  labels: 'Labels',
  access_levels: 'Access levels',
  documents: 'Documents',
  elements: 'Elements',
  measures: 'Recorded measures',
  building_files: 'BuildingSync or HPXML files',
  'cycles>=2': 'Two or more cycles',
}

const COLUMN_NEED = /^(column|extra):(.+)$/

// A key for the kind of answer a question needs, which the template translates
export const intentLabel = (intent: string): string => INTENT_LABELS[intent] ?? intent

/**
 * A key for a kind of data that a question needs (with the column's name, for a column), which the template translates:
 * `meters`, `documents`, `column:site_eui`, and so on
 */
export const dataLabel = (need: string): { key: string; params?: { name: string } } => {
  const column = COLUMN_NEED.exec(need)
  if (column) return { key: column[1] === 'extra' ? 'Extra data column {{name}}' : 'Column {{name}}', params: { name: column[2] } }

  return { key: DATA_LABELS[need] ?? need }
}

// Whether a question is among those the user looks for: its words, or its topic's
export const questionMatches = (question: AgentMapQuestion, topicTitle: string, search: string): boolean => {
  const words = search.trim().toLowerCase()
  if (!words) return true

  return question.text.toLowerCase().includes(words) || topicTitle.toLowerCase().includes(words)
}
