import type { AfterViewInit, OnInit } from '@angular/core'
import { ChangeDetectionStrategy, Component, DestroyRef, inject, ViewChild } from '@angular/core'
import { takeUntilDestroyed } from '@angular/core/rxjs-interop'
import type { MatDrawer } from '@angular/material/sidenav'
import { ActivatedRoute, RouterOutlet } from '@angular/router'
import { combineLatest, filter, switchMap, tap } from 'rxjs'
import { agentFeatureOn, AgentService, InventoryService, UbidService, UserService } from '@seed/api'
import type { NavigationItem } from '@seed/components'
import { DrawerService, VerticalNavigationComponent } from '@seed/components'
import { ScrollResetDirective } from '@seed/directives'
import { MaterialImports } from '@seed/materials'
import type { InventoryType } from '../inventory/inventory.types'

@Component({
  selector: 'seed-inventory-detail-layout',
  templateUrl: './detail-layout.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [MaterialImports, RouterOutlet, ScrollResetDirective, VerticalNavigationComponent],
})
export class DetailLayoutComponent implements AfterViewInit, OnInit {
  @ViewChild('drawer') drawer!: MatDrawer
  private _agentService = inject(AgentService)
  private _drawerService = inject(DrawerService)
  private _activatedRoute = inject(ActivatedRoute)
  private _destroyRef = inject(DestroyRef)
  private _userService = inject(UserService)
  private _ubidService = inject(UbidService)
  private _inventoryService = inject(InventoryService)
  viewId: number
  type: InventoryType
  orgId: number
  agentEnabled = false
  displayName: string
  detailNavigationMenu: NavigationItem[] = []

  ngOnInit() {
    this._agentService.status$.pipe(takeUntilDestroyed(this._destroyRef)).subscribe((status) => {
      // The Agent-Assisted Analysis page has property questions and efficiency advice
      this.agentEnabled = agentFeatureOn(status, 'property_questions') || agentFeatureOn(status, 'efficiency_advice')
      if (this.type) this._setNavigationMenu()
    })

    // The router keeps this layout when going from one record to another (e.g. to a paired tax lot), so follow the
    // route's type and ID rather than reading them once
    combineLatest([this._activatedRoute.paramMap, this._userService.currentOrganizationId$])
      .pipe(
        tap(([params, orgId]) => {
          this.orgId = orgId
          this._setRecord(params.get('type') as InventoryType, parseInt(params.get('id')))
        }),
        filter(() => Boolean(this.orgId && this.viewId && this.type)),
        // Loads the record for the pages; they read it from the service
        switchMap(() => this._inventoryService.getView(this.orgId, this.viewId, this.type)),
        tap(() => {
          this._ubidService.list(this.orgId, this.viewId, this.type)
        }),
        takeUntilDestroyed(this._destroyRef),
      )
      .subscribe()
  }

  ngAfterViewInit() {
    this._drawerService.setDrawer(this.drawer)
  }

  private _setRecord(type: InventoryType, viewId: number): void {
    if (type === this.type && viewId === this.viewId) return

    this.type = type
    this.viewId = viewId
    this.displayName = type === 'taxlots' ? 'Tax Lot' : 'Property'
    this._setNavigationMenu()
  }

  private _setNavigationMenu(): void {
    this.detailNavigationMenu = [
      {
        id: `${this.type}/detail`,
        title: this.displayName,
        type: 'group',
        children: this._pages(this.type, this.viewId),
      },
    ]
  }

  // Detail, then the record's other pages alphabetically, as in the organization settings
  private _pages(type: InventoryType, viewId: number): NavigationItem[] {
    const page = (path: string, title: string, exactMatch = false): NavigationItem => ({
      id: `${type}/${viewId}/${path}`,
      link: `/${type}/${viewId}/${path}`,
      title,
      type: 'basic',
      exactMatch,
    })
    const detail = page('', 'Detail', true)
    const divider: NavigationItem = { id: `${type}/${viewId}/divider`, type: 'divider' }
    const pages
      = type === 'taxlots'
        ? [page('column-detail-profiles', 'Column Detail Profiles'), page('cross-cycles', 'Cross Cycles'), page('notes', 'Notes'), page('ubids', 'UBIDs', true)]
        : [
            ...(this.agentEnabled ? [page('agent', 'Agent-Assisted Analysis', true)] : []),
            page('analyses', 'Analyses', true),
            page('column-detail-profiles', 'Column Detail Profiles'),
            page('cross-cycles', 'Cross Cycles'),
            page('meters', 'Meters', true),
            page('notes', 'Notes'),
            page('sensors', 'Sensors', true),
            page('timeline', 'Timeline', true),
            page('ubids', 'UBIDs', true),
          ]
    return [detail, divider, ...pages]
  }
}
