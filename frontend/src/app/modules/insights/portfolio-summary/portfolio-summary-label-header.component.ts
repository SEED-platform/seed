import type { OnDestroy } from '@angular/core'
import { ChangeDetectionStrategy, Component } from '@angular/core'
import type { IHeaderAngularComp } from 'ag-grid-angular'
import type { IHeaderParams } from 'ag-grid-community'
import type { LabelColumnKey, PortfolioSummaryGridContext } from './portfolio-summary.types'

@Component({
  selector: 'seed-portfolio-summary-label-header',
  template: `
    <div class="flex w-full cursor-pointer items-center gap-2 overflow-hidden" (click)="toggle()">
      <span class="material-icons-outlined" style="font-size:14px;line-height:1;" aria-hidden="true">{{
        expanded ? 'chevron_left' : 'chevron_right'
      }}</span>
      @if (expanded) {
        <span class="my-auto truncate">{{ displayName }}</span>
      }
    </div>
  `,
  changeDetection: ChangeDetectionStrategy.Eager,
  standalone: true,
})
export class PortfolioSummaryLabelHeaderComponent implements IHeaderAngularComp, OnDestroy {
  displayName = ''
  expanded = false

  private _key: LabelColumnKey = 'baseline'
  private _params!: IHeaderParams<unknown, PortfolioSummaryGridContext>

  agInit(params: IHeaderParams<unknown, PortfolioSummaryGridContext>): void {
    this._params = params
    this.displayName = params.displayName
    this._key = params.column.getColId() === 'baseline_labels' ? 'baseline' : 'current'
    this.expanded = params.context?.labelsExpanded[this._key] ?? false
    // ag-grid owns header focus, so listen on the header cell itself for keyboard toggling
    params.eGridHeader.addEventListener('keydown', this._onKeyDown)
    this._updateHeaderAria()
  }

  refresh(params: IHeaderParams<unknown, PortfolioSummaryGridContext>): boolean {
    this._params = params
    this.displayName = params.displayName
    this.expanded = params.context?.labelsExpanded[this._key] ?? false
    this._updateHeaderAria()
    return true
  }

  ngOnDestroy(): void {
    this._params?.eGridHeader.removeEventListener('keydown', this._onKeyDown)
  }

  toggle(): void {
    this._params.context?.toggleLabels(this._key)
    this.expanded = this._params.context?.labelsExpanded[this._key] ?? false
    this._updateHeaderAria()
  }

  private _onKeyDown = (event: KeyboardEvent) => {
    if (event.key !== 'Enter' && event.key !== ' ') return
    event.preventDefault()
    this.toggle()
  }

  // The collapsed header shows only a chevron, so the header cell carries the column name and expanded state
  private _updateHeaderAria(): void {
    const header = this._params.eGridHeader
    header.setAttribute('aria-expanded', String(this.expanded))
    header.setAttribute('aria-label', this.displayName)
  }
}
