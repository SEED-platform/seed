import type { ColDef, GridApi } from 'ag-grid-community'
import type { Column } from '@seed/api'
import type { AgFilter, FilterSortChip, FilterType } from 'app/modules/inventory/inventory.types'

type FilterArgs = { filter?: string | number; filterTo?: string | number }

/* Translates a key and fills its {{param}} placeholders, e.g. with TranslocoService.translate */
export type FilterTranslateFn = (key: string, params?: Record<string, string | number>) => string

// The default for callers that don't translate: the English key with its params filled in
const fillParams: FilterTranslateFn = (key, params = {}) =>
  key.replace(/\{\{\s*(\w+)\s*\}\}/g, (_match, name: string) => `${params[name] ?? ''}`)

const FILTER_DESCRIPTIONS: Record<FilterType, (args: FilterArgs, translate: FilterTranslateFn) => string> = {
  contains: ({ filter }, translate) => translate('contains {{value}}', { value: filter }),
  notContains: ({ filter }, translate) => translate('does not contain {{value}}', { value: filter }),
  equals: ({ filter }) => `= ${filter}`,
  notEqual: ({ filter }) => `!= ${filter}`,
  startsWith: ({ filter }, translate) => translate('starts with {{value}}', { value: filter }),
  endsWith: ({ filter }, translate) => translate('ends with {{value}}', { value: filter }),
  blank: (_args, translate) => translate('is blank'),
  notBlank: (_args, translate) => translate('is not blank'),
  greaterThan: ({ filter }) => `> ${filter}`,
  greaterThanOrEqual: ({ filter }) => `>= ${filter}`,
  lessThan: ({ filter }) => `< ${filter}`,
  lessThanOrEqual: ({ filter }) => `<= ${filter}`,
  inRange: ({ filter, filterTo }, translate) => translate('is between {{from}} and {{to}}', { from: filter, to: filterTo }),
}

// The lookups the legacy UI's filters use
const LEGACY_FILTER_TYPES = new Map<string, FilterType>([
  ['exact', 'equals'],
  ['icontains', 'contains'],
  ['gt', 'greaterThan'],
  ['gte', 'greaterThanOrEqual'],
  ['lt', 'lessThan'],
  ['lte', 'lessThanOrEqual'],
  ['ne', 'notEqual'],
])

/*
 * A saved filter's column and ag-grid filter model. The legacy UI's filters (e.g., in its filter groups) are strings keyed
 * by `{column}__{lookup}` (or just the column, for an exact match); those with other lookups are shown as is.
 */
const toColumnFilter = (key: string, model: unknown): [string, AgFilter] => {
  if (typeof model !== 'string') return [key, model]

  const [columnName, lookup = 'exact'] = key.split('__')
  const type = LEGACY_FILTER_TYPES.get(lookup)
  return type ? [columnName, { type, filter: model }] : [key, { type: 'equals', filter: model }]
}

/*
 * ag-grid date filters store their values in `dateFrom`/`dateTo` instead of `filter`/`filterTo`, as 'YYYY-MM-DD' or,
 * for date-time columns and filters saved before ag-grid 36, with a time after a space or 'T'; show just the date portion.
 */
const toFilterArgs = (condition: AgFilter): FilterArgs => {
  if (condition.dateFrom === undefined && condition.dateTo === undefined) return condition
  return {
    filter: condition.dateFrom?.split(/[ T]/)[0],
    filterTo: condition.dateTo?.split(/[ T]/)[0],
  }
}

const describeCondition = (condition: AgFilter, translate: FilterTranslateFn): string => {
  const describe = FILTER_DESCRIPTIONS[condition.type]
  return describe ? describe(toFilterArgs(condition), translate) : (condition.type ?? '')
}

export const buildFilterDisplayName = (colDef: ColDef, filterModel: AgFilter, translate: FilterTranslateFn = fillParams): string => {
  const { conditions, operator } = filterModel
  const header = colDef.headerName

  if (conditions?.length) {
    const joiner = ` ${translate(operator === 'OR' ? 'or' : 'and')} `
    return `${header} ${conditions.map((condition) => describeCondition(condition, translate)).join(joiner)}`
  }

  return `${header} ${describeCondition(filterModel, translate)}`
}

/*
 * Converts an ag-grid filter model (keyed by column id), which saved filters can mix with the legacy UI's, into removable
 * filter chips. `columns` is an optional fallback for the names of filtered columns that aren't in `columnDefs` (e.g., access levels).
 * Pass `translate` (e.g., TranslocoService.translate) to translate the filter descriptions; they're in English otherwise.
 */
export const buildFilterChips = ({
  filterModel,
  columnDefs,
  columns = [],
  translate = fillParams,
}: {
  filterModel: Record<string, unknown>;
  columnDefs: ColDef[];
  columns?: Column[];
  translate?: FilterTranslateFn;
}): FilterSortChip[] => {
  return Object.entries(filterModel ?? {}).map(([key, model]) => {
    const [columnName, filter] = toColumnFilter(key, model)
    const colDef = columnDefs.find(({ colId, field }) => field === columnName || colId === columnName)
    if (colDef) {
      return {
        field: colDef.field ?? columnName,
        displayName: buildFilterDisplayName(colDef, filter, translate),
        original: key,
      }
    }
    const column = columns.find((c) => c.name === columnName)
    return {
      field: columnName,
      displayName: buildFilterDisplayName({ headerName: column?.display_name ?? columnName }, filter, translate),
      original: key,
    }
  })
}

/* Clears a single column's filter, leaving every other filter in place */
export const removeGridFilter = (gridApi: GridApi, columnName: string): void => {
  const currentFilters = gridApi.getFilterModel()
  Reflect.deleteProperty(currentFilters, columnName)
  gridApi.setFilterModel(currentFilters)
}
