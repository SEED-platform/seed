import type { AgentKnowledgeKind } from '@seed/api'

const KIND_CLASSES: Record<AgentKnowledgeKind, string> = {
  TKBL: 'bg-teal-100 text-teal-900 dark:bg-teal-900 dark:text-teal-100',
  TRM: 'bg-indigo-100 text-indigo-900 dark:bg-indigo-900 dark:text-indigo-100',
  Other: 'bg-gray-200 text-gray-800 dark:bg-gray-700 dark:text-gray-100',
}

/**
 * The colors of the badge of a kind of document. The kind is always spelled out too, so it isn't conveyed by color alone.
 */
export const agentKindClass = (kind: AgentKnowledgeKind): string => KIND_CLASSES[kind] ?? KIND_CLASSES.Other
