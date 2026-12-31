import type { LabelOperator, LabelSelections, UserLabelSettings } from '@seed/api'

const SELECTION_KEYS: Record<LabelOperator, keyof LabelSelections> = { and: 'andLabels', or: 'orLabels', exclude: 'excludeLabels' }

export const NO_LABEL_SELECTIONS: LabelSelections = { andLabels: [], orLabels: [], excludeLabels: [] }

export const hasLabelSelections = ({ andLabels, orLabels, excludeLabels }: LabelSelections): boolean =>
  andLabels.length + orLabels.length + excludeLabels.length > 0

export const isLabelSelected = (selections: LabelSelections, labelId: number, operator: LabelOperator): boolean =>
  selections[SELECTION_KEYS[operator]].includes(labelId)

const keepLabels = (selections: LabelSelections, keep: (labelId: number) => boolean): LabelSelections => ({
  andLabels: selections.andLabels.filter(keep),
  orLabels: selections.orLabels.filter(keep),
  excludeLabels: selections.excludeLabels.filter(keep),
})

// Selects a label for one operator, replacing any other it was selected for, or clears it if it was already selected for that one
export const toggleLabel = (selections: LabelSelections, labelId: number, operator: LabelOperator): LabelSelections => {
  const toggled = keepLabels(selections, (id) => id !== labelId)
  if (!isLabelSelected(selections, labelId, operator)) toggled[SELECTION_KEYS[operator]].push(labelId)
  return toggled
}

// The user's saved selections of the labels that can be chosen. The Map used to save one operator for all of them.
export const savedLabelSelections = (saved: UserLabelSettings | undefined, labelIds: number[]): LabelSelections => {
  if (!saved) return NO_LABEL_SELECTIONS
  const selections = 'ids' in saved ? { ...NO_LABEL_SELECTIONS, [SELECTION_KEYS[saved.operator]]: saved.ids } : saved
  return keepLabels(selections, (id) => labelIds.includes(id))
}

// Whether a record's labels include every AND label, any OR label, and no Exclude label
export const matchesLabelSelections = (labelIds: number[], { andLabels, orLabels, excludeLabels }: LabelSelections): boolean =>
  andLabels.every((id) => labelIds.includes(id))
  && (!orLabels.length || orLabels.some((id) => labelIds.includes(id)))
  && !excludeLabels.some((id) => labelIds.includes(id))
