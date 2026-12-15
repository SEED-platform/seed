import type { FlexibleConnectedPositionStrategyOrigin, OverlayRef } from '@angular/cdk/overlay'
import { Overlay } from '@angular/cdk/overlay'
import { TemplatePortal } from '@angular/cdk/portal'
import type { AfterViewInit, OnDestroy, TemplateRef } from '@angular/core'
import { ChangeDetectionStrategy, Component, inject, ViewChild, ViewContainerRef } from '@angular/core'
import { TranslocoDirective } from '@jsverse/transloco'
import type { IHeaderAngularComp } from 'ag-grid-angular'
import type { Column, GridApi, IHeaderParams } from 'ag-grid-community'
import { Subject } from 'rxjs'
import { takeUntil } from 'rxjs/operators'
import { MaterialImports } from '@seed/materials'
import { ConfigService } from '@seed/services'

@Component({
  selector: 'seed-portfolio-summary-header-menu',
  templateUrl: './portfolio-summary-header-menu.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [MaterialImports, TranslocoDirective],
})
export class PortfolioSummaryHeaderMenuComponent implements IHeaderAngularComp, AfterViewInit, OnDestroy {
  @ViewChild('menu') menuTemplate!: TemplateRef<unknown>
  @ViewChild('trigger') trigger!: FlexibleConnectedPositionStrategyOrigin

  private _configService = inject(ConfigService)
  private _overlay = inject(Overlay)
  private _unsubscribeAll$ = new Subject<void>()
  private _vcr = inject(ViewContainerRef)
  private _openedWithKeyboard = false
  column: Column<unknown>
  gridApi: GridApi
  overlayRef: OverlayRef
  params: IHeaderParams
  pinState: unknown
  scheme: 'dark' | 'light'
  sortIcon = ''

  get isOpen(): boolean {
    return this.overlayRef?.hasAttached() ?? false
  }

  agInit(params: IHeaderParams): void {
    this.params = params
    this.column = params.column
    this.gridApi = params.api
    // ag-grid owns header focus, so listen on the header cell itself for the menu shortcut
    params.eGridHeader.addEventListener('keydown', this._onHeaderKeyDown)
    params.eGridHeader.setAttribute('aria-keyshortcuts', 'Alt+ArrowDown')
  }

  ngAfterViewInit(): void {
    this._configService.scheme$.pipe(takeUntil(this._unsubscribeAll$)).subscribe((scheme) => {
      this.scheme = scheme
    })
    this._setOverlay()
    this._updateSortState()
    this.pinState = this.column.isPinned()
    this.column.addEventListener('sortChanged', () => {
      this._updateSortState()
    })
    this.gridApi.addEventListener('columnPinned', () => {
      this.pinState = this.column.isPinned()
    })
  }

  ngOnDestroy(): void {
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
    this.params?.eGridHeader.removeEventListener('keydown', this._onHeaderKeyDown)
    this.overlayRef?.dispose()
  }

  toggleMenu({ viaKeyboard = false }: { viaKeyboard?: boolean } = {}): void {
    this._openedWithKeyboard = viaKeyboard
    if (this.overlayRef?.hasAttached()) {
      this.overlayRef.detach()
    } else {
      const portal = new TemplatePortal(this.menuTemplate, this._vcr)
      this.overlayRef?.attach(portal)
      this._menuItems()[0]?.focus()
    }
  }

  // Arrow keys move between items, Escape/Tab close the menu and return focus to the column header
  onMenuKeyDown(event: KeyboardEvent): void {
    const items = this._menuItems()
    const current = items.indexOf(document.activeElement as HTMLButtonElement)

    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      const step = event.key === 'ArrowDown' ? 1 : -1
      items[(current + step + items.length) % items.length]?.focus()
    } else if (event.key === 'Home' || event.key === 'End') {
      event.preventDefault()
      items[event.key === 'Home' ? 0 : items.length - 1]?.focus()
    } else if (event.key === 'Escape' || event.key === 'Tab') {
      event.preventDefault()
      this._detach()
    }
  }

  sortCol(direction: 'asc' | 'desc' | null): void {
    this.gridApi.applyColumnState({
      state: [{ colId: this.params.column.getColId(), sort: direction }],
      defaultState: { sort: null },
    })
    this._detach()
  }

  pinCol(direction: 'left' | 'right' | null): void {
    // Before pinning, which replaces this header (and its menu)
    this._detach()
    this.gridApi.setColumnsPinned([this.column], direction)
  }

  hideCol(): void {
    // Before hiding, which removes this header (and its menu)
    this._detach()
    this.gridApi.setColumnsVisible([this.column], false)
  }

  refresh(): boolean {
    return true
  }

  private _updateSortState(): void {
    const state = this.gridApi.getColumnState().find((col) => col.colId === this.params.column.getColId())
    const sortDir = state?.sort ?? null
    if (sortDir === 'asc') this.sortIcon = 'fa-solid:arrow-up'
    else if (sortDir === 'desc') this.sortIcon = 'fa-solid:arrow-down'
    else this.sortIcon = ''
  }

  private _setOverlay(): void {
    const positionStrategy = this._overlay
      .position()
      .flexibleConnectedTo(this.trigger)
      .withPositions([{ originX: 'end', originY: 'bottom', overlayX: 'start', overlayY: 'top' }])

    this.overlayRef = this._overlay.create({
      positionStrategy,
      hasBackdrop: true,
      backdropClass: 'transparent-backdrop',
    })

    this.overlayRef
      .backdropClick()
      .pipe(takeUntil(this._unsubscribeAll$))
      .subscribe(() => {
        this.overlayRef.detach()
      })
  }

  // Returns focus to the column header when the menu was opened from the keyboard or holds focus
  private _detach(): void {
    const restoreFocus = this._openedWithKeyboard || this.overlayRef.overlayElement?.contains(document.activeElement)
    this.overlayRef.detach()
    if (restoreFocus) {
      this.params.eGridHeader.focus()
    }
  }

  private _onHeaderKeyDown = (event: KeyboardEvent) => {
    if (event.altKey && event.key === 'ArrowDown') {
      event.preventDefault()
      event.stopPropagation()
      this.toggleMenu({ viaKeyboard: true })
    }
  }

  private _menuItems(): HTMLButtonElement[] {
    return Array.from(this.overlayRef?.overlayElement?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]') ?? [])
  }
}
