import type { AfterViewInit, OnInit } from '@angular/core'
import { ChangeDetectionStrategy, Component, DestroyRef, inject, ViewChild } from '@angular/core'
import { takeUntilDestroyed } from '@angular/core/rxjs-interop'
import type { MatDrawer } from '@angular/material/sidenav'
import { ActivatedRoute, RouterOutlet } from '@angular/router'
import { filter, forkJoin, switchMap, tap } from 'rxjs'
import { agentFeatureOn, AgentService, InventoryService, UbidService, UserService } from '@seed/api'
import type { NavigationItem } from '@seed/components'
import { DrawerService, VerticalNavigationComponent } from '@seed/components'
import { ScrollResetDirective } from '@seed/directives'
import { MaterialImports } from '@seed/materials'
import type { InventoryType } from '../inventory/inventory.types'

// The links of a record's pages. The ids are those of the links' items, which stay as they were.
export const detailNavigationItems = ({ type, viewId }: { type: InventoryType; viewId: number }) => {
  const basic = ({ id, path, title, exactMatch }: { id: string; path: string; title: string; exactMatch?: boolean }): NavigationItem => ({
    id,
    link: path,
    ...(exactMatch ? { exactMatch } : {}),
    title,
    type: 'basic',
  })

  return {
    analyses: basic({ id: `properties/${viewId}}/analyses`, path: `/properties/${viewId}/analyses`, title: 'Analyses', exactMatch: true }),
    agent: basic({ id: `properties/${viewId}/agent`, path: `/properties/${viewId}/agent`, title: 'Agent-Assisted Analysis', exactMatch: true }),
    detail: basic({ id: `${type}/${viewId}}/`, path: `/${type}/${viewId}/`, title: 'Detail', exactMatch: true }),
    columnDetailProfiles: basic({
      id: `${type}/${viewId}/column-detail-profiles`,
      path: `/${type}/${viewId}/column-detail-profiles`,
      title: 'Column Detail Profiles',
    }),
    crossCycles: basic({ id: `${type}/${viewId}/cross-cycles`, path: `/${type}/${viewId}/cross-cycles`, title: 'Cross Cycles' }),
    meters: basic({ id: `properties/${viewId}}/meters`, path: `/properties/${viewId}/meters`, title: 'Meters', exactMatch: true }),
    notes: basic({ id: `${type}/${viewId}/notes`, path: `/${type}/${viewId}/notes`, title: 'Notes' }),
    sensors: basic({ id: `properties/${viewId}}/sensors`, path: `/properties/${viewId}/sensors`, title: 'Sensors', exactMatch: true }),
    timeline: basic({ id: `properties/${viewId}}/timeline`, path: `/properties/${viewId}/timeline`, title: 'Timeline', exactMatch: true }),
    ubids: basic({ id: `${type}/${viewId}}/ubids`, path: `/${type}/${viewId}/ubids`, title: 'UBIDs', exactMatch: true }),
  }
}

@Component({
  selector: 'seed-inventory-detail-layout',
  templateUrl: './detail-layout.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [MaterialImports, RouterOutlet, ScrollResetDirective, VerticalNavigationComponent],
})
export class DetailLayoutComponent implements AfterViewInit, OnInit {
  @ViewChild('drawer') drawer!: MatDrawer
  private _agentService = inject(AgentService)
  private _destroyRef = inject(DestroyRef)
  private _drawerService = inject(DrawerService)
  private _activatedRoute = inject(ActivatedRoute)
  private _userService = inject(UserService)
  private _ubidService = inject(UbidService)
  private _inventoryService = inject(InventoryService)
  viewId = parseInt(this._activatedRoute.snapshot.paramMap.get('id'))
  type = this._activatedRoute.snapshot.paramMap.get('type') as InventoryType
  orgId: number
  agentEnabled = false
  displayName = this.type === 'taxlots' ? 'Tax Lot' : 'Property'
  // The links, which target the record shown (the layout stays when the route moves to another record)
  items = detailNavigationItems({ type: this.type, viewId: this.viewId })
  detailNavigationMenu: NavigationItem[] = this.buildNavigationMenu()

  ngOnInit() {
    this.initStreams()
  }

  // Links to the agent only when the server has it on, and only for properties
  buildNavigationMenu(): NavigationItem[] {
    const { detail, analyses, agent, columnDetailProfiles, crossCycles, meters, notes, sensors, timeline, ubids } = this.items
    const propertyChildren = [
      detail,
      analyses,
      columnDetailProfiles,
      crossCycles,
      meters,
      notes,
      ...(this.agentEnabled ? [agent] : []),
      sensors,
      timeline,
      ubids,
    ]

    return [
      {
        id: `${this.type}/detail`,
        title: this.displayName,
        type: 'group',
        children: this.type === 'taxlots' ? [detail, columnDetailProfiles, crossCycles, notes, ubids] : propertyChildren,
      },
    ]
  }

  // Points the links at another record
  setViewId(viewId: number) {
    this.viewId = viewId
    this.items = detailNavigationItems({ type: this.type, viewId })
    // The navigation is an input that only changes with a new array (and its items, with new ones)
    this.detailNavigationMenu = this.buildNavigationMenu()
  }

  initStreams() {
    // The route reuses this layout when it moves from one record to another
    this._activatedRoute.paramMap.pipe(takeUntilDestroyed(this._destroyRef)).subscribe((params) => {
      const viewId = parseInt(params.get('id'))
      if (viewId !== this.viewId) this.setViewId(viewId)
    })

    this._agentService.status$.pipe(takeUntilDestroyed(this._destroyRef)).subscribe((status) => {
      // The Agent-Assisted Analysis page has property questions and efficiency advice
      this.agentEnabled = agentFeatureOn(status, 'property_questions') || agentFeatureOn(status, 'efficiency_advice')
      this.detailNavigationMenu = this.buildNavigationMenu()
    })

    this._userService.currentOrganizationId$
      .pipe(
        tap((orgId) => {
          this.orgId = orgId
        }),
        // endpoints that return observables and initiate streams
        filter(() => Boolean(this.orgId && this.viewId && this.type)),
        switchMap(() => forkJoin([this._inventoryService.getView(this.orgId, this.viewId, this.type)])),
        // endpoints that initiate streams
        tap(() => {
          this._ubidService.list(this.orgId, this.viewId, this.type)
        }),
      )
      .subscribe()
  }

  ngAfterViewInit() {
    this._drawerService.setDrawer(this.drawer)
  }
}
