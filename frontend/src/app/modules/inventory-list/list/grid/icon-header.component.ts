import type { OnDestroy } from '@angular/core'
import { ChangeDetectionStrategy, Component, computed, signal } from '@angular/core'
import type { IHeaderAngularComp } from 'ag-grid-angular'
import type { IHeaderParams } from 'ag-grid-community'
import { MaterialImports } from '@seed/materials'

type IconHeaderParams = IHeaderParams & {
  icon: string;
  tooltip: string;
}

type Sort = 'asc' | 'desc' | null

// As the other columns' headings show their sorts (see `CellHeaderMenuComponent`)
const SORT_ICONS = { asc: 'fa-solid:arrow-up', desc: 'fa-solid:arrow-down' }

/*
 * A column's icon as its heading. The heading of a sortable column sorts when clicked, in the order of the column's
 * `sortingOrder` (ag-grid does the same for Enter on a focused header), and shows the direction it is sorted in.
 */
@Component({
  selector: 'seed-icon-header',
  template: `
    <span class="material-icons-outlined text-base" [title]="tooltip" [attr.aria-label]="tooltip" role="img">{{ icon }}</span>
    @if (sortIcon()) {
      <mat-icon class="icon-size-3" [svgIcon]="sortIcon()"></mat-icon>
    }
  `,
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [MaterialImports],
  host: { '[class.cursor-pointer]': 'sortable', '(click)': 'sort()' },
  styles: `
    :host {
      display: flex;
      align-items: center;
      justify-content: center;
      width: 100%;
      height: 100%;
    }
  `,
})
export class IconHeaderComponent implements IHeaderAngularComp, OnDestroy {
  icon = ''
  sortable = false
  tooltip = ''
  private readonly _sort = signal<Sort>(null)
  readonly sortIcon = computed(() => SORT_ICONS[this._sort()] ?? '')
  private _params: IconHeaderParams

  agInit(params: IconHeaderParams): void {
    this._params = params
    this.icon = params.icon ?? ''
    this.tooltip = params.tooltip ?? params.displayName ?? ''
    this.sortable = params.enableSorting
    this._updateSort()
    params.column.addEventListener('sortChanged', this._updateSort)
  }

  refresh(): boolean {
    return false
  }

  ngOnDestroy(): void {
    this._params?.column.removeEventListener('sortChanged', this._updateSort)
  }

  // A single sort, as the column menu's: it replaces the sort of another column
  sort(): void {
    if (this.sortable) this._params.progressSort(false)
  }

  private _updateSort = (): void => {
    const state = this._params.api.getColumnState().find(({ colId }) => colId === this._params.column.getColId())
    this._sort.set(state?.sort ?? null)
  }
}
