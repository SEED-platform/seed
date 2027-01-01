import { ChangeDetectionStrategy, Component, signal } from '@angular/core'
import type { ICellRendererAngularComp } from 'ag-grid-angular'
import type { CellClickedEvent, ColDef, ICellRendererParams } from 'ag-grid-community'
import { sortBy } from 'lodash-es'
import type { ActionType } from './action-button.component'
import { ACTION_ORDER, ActionButtonComponent } from './action-button.component'

export type GridAction = { action: ActionType; label: string; disabled?: boolean }

type ActionButtonsCellParams = ICellRendererParams & { actions: GridAction[] }

@Component({
  selector: 'seed-action-buttons-cell',
  template: `
    @for (item of actions(); track item.action) {
      <seed-action-button [action]="item.action" [compact]="true" [disabled]="!!item.disabled" [label]="item.label"></seed-action-button>
    }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
  // As tall as a default row, so the buttons stay beside the first line of a taller one
  host: { class: 'flex h-full max-h-10.5 items-center gap-1' },
  imports: [ActionButtonComponent],
})
export class ActionButtonsCellComponent implements ICellRendererAngularComp {
  protected readonly actions = signal<GridAction[]>([])

  agInit(params: ActionButtonsCellParams) {
    this.refresh(params)
  }

  refresh({ actions }: ActionButtonsCellParams) {
    this.actions.set(sortBy(actions, ({ action }) => ACTION_ORDER.indexOf(action)))
    return true
  }
}

/** The `data-action` of what was clicked in a cell, from `actionButtons()` or any other element that has one */
export const clickedAction = ({ event }: CellClickedEvent): string | null =>
  (event?.target as Element | null)?.closest('[data-action]')?.getAttribute('data-action') ?? null

/**
 * The part of a column definition that shows a row's actions as icon buttons, in the standard order. Handle them in the
 * grid's `cellClicked` with `clickedAction(event)`.
 */
export const actionButtons = <T>(
  getActions: (data: T) => GridAction[],
): Pick<ColDef<T>, 'cellRenderer' | 'cellRendererParams' | 'filter' | 'sortable'> => ({
  cellRenderer: ActionButtonsCellComponent,
  cellRendererParams: ({ data }: { data?: T }) => ({ actions: data ? getActions(data) : [] }),
  filter: false,
  sortable: false,
})
