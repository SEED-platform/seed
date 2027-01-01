import { CommonModule } from '@angular/common'
import type { HttpErrorResponse } from '@angular/common/http'
import { HttpClient } from '@angular/common/http'
import type { OnDestroy, OnInit } from '@angular/core'
import { ChangeDetectionStrategy, Component, inject } from '@angular/core'
import { ActivatedRoute } from '@angular/router'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import type { Observable } from 'rxjs'
import { catchError, EMPTY, finalize, forkJoin, map, of, Subject, switchMap, takeUntil, tap } from 'rxjs'
import type { OrganizationUser, Scenario } from '@seed/api'
import { CycleService, InventoryService, OrganizationService, UserService } from '@seed/api'
import { NotFoundComponent, PageComponent } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import { ErrorService } from '@seed/services'
import { formatDate, formatDateTime } from '@seed/utils'
import type { InventoryType } from 'app/modules/inventory/inventory.types'
import type { TimelineCycle, TimelineEvent, TimelineEventsResponse } from './timeline.types'

@Component({
  selector: 'seed-inventory-detail-timeline',
  templateUrl: './timeline.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [CommonModule, MaterialImports, NotFoundComponent, PageComponent, TranslocoDirective],
})
export class TimelineComponent implements OnDestroy, OnInit {
  protected readonly formatDate = formatDate
  protected readonly formatDateTime = formatDateTime
  private _cycleService = inject(CycleService)
  private _errorService = inject(ErrorService)
  private _httpClient = inject(HttpClient)
  private _inventoryService = inject(InventoryService)
  private _organizationService = inject(OrganizationService)
  private _route = inject(ActivatedRoute)
  private _transloco = inject(TranslocoService)
  private _userService = inject(UserService)
  private readonly _unsubscribeAll$ = new Subject<void>()

  cycleNameById: Record<number, string> = {}
  error = false
  loading = true
  orgUsers: OrganizationUser[] = []
  sortDesc = false
  timeline: TimelineCycle[] = []
  type: InventoryType
  viewDisplayField$: Observable<string>
  viewId: number

  readonly eventLabel: Record<string, string> = {
    NoteEvent: 'Note',
    AnalysisEvent: 'Analysis',
    ATEvent: 'Audit Template Upload',
  }

  readonly eventIcon: Record<string, string> = {
    NoteEvent: 'fa-solid:note-sticky',
    AnalysisEvent: 'fa-solid:chart-line',
    ATEvent: 'fa-solid:file-import',
  }

  ngOnInit(): void {
    const params = this._route.parent?.snapshot.paramMap
    this.viewId = parseInt(params?.get('id') ?? '0')
    this.type = (params?.get('type') as InventoryType) ?? 'properties'
    this.viewDisplayField$ = this._organizationService.getViewDisplayField(this.viewId, this.type)

    // On a direct page load the cycles can arrive after the events, so keep listening for them
    this._cycleService.cycles$.pipe(takeUntil(this._unsubscribeAll$)).subscribe((cycles) => {
      this.cycleNameById = cycles.reduce<Record<number, string>>((acc, c) => ({ ...acc, [c.id]: c.name }), {})
    })

    this._userService.currentOrganizationId$
      .pipe(
        switchMap((orgId) => this.loadTimeline(orgId)),
        takeUntil(this._unsubscribeAll$),
      )
      .subscribe()
  }

  loadTimeline(orgId: number): Observable<TimelineEvent[]> {
    this.loading = true
    this.error = false
    this.timeline = []

    return forkJoin({
      view: this._inventoryService.getView(orgId, this.viewId, this.type),
      // Users only add names to the events, so show the timeline without them if they fail
      users: this._organizationService.getOrganizationUsers(orgId).pipe(catchError(() => of<OrganizationUser[]>([]))),
    }).pipe(
      switchMap(({ view, users }) => {
        this.orgUsers = users
        const inventoryId = this.type === 'taxlots' ? view.taxlot?.id : view.property?.id
        return this.getEvents(orgId, inventoryId)
      }),
      tap((events) => {
        this.buildTimeline(events)
      }),
      // The services already reported the error
      catchError(() => {
        this.error = true
        return EMPTY
      }),
      finalize(() => {
        this.loading = false
      }),
    )
  }

  getEvents(orgId: number, inventoryId: number): Observable<TimelineEvent[]> {
    const url = `/api/v3/${this.type}/${inventoryId}/events/`
    return this._httpClient.get<TimelineEventsResponse>(url, { params: { organization_id: orgId } }).pipe(
      map(({ data }) => data ?? []),
      catchError((error: HttpErrorResponse) => {
        return this._errorService.handleError(error, this._transloco.translate('Error fetching timeline events'))
      }),
    )
  }

  buildTimeline(events: TimelineEvent[]): void {
    events.sort((a, b) =>
      this.sortDesc
        ? new Date(a.modified).getTime() - new Date(b.modified).getTime()
        : new Date(b.modified).getTime() - new Date(a.modified).getTime(),
    )

    const byCycle: Record<number, TimelineCycle> = {}
    for (const event of events) {
      if (!byCycle[event.cycle]) {
        byCycle[event.cycle] = { cycle: event.cycle, cycle_end_date: event.cycle_end_date, events: [] }
      }
      byCycle[event.cycle].events.push(event)
    }

    this.timeline = Object.values(byCycle).sort((a, b) =>
      this.sortDesc
        ? new Date(a.cycle_end_date).getTime() - new Date(b.cycle_end_date).getTime()
        : new Date(b.cycle_end_date).getTime() - new Date(a.cycle_end_date).getTime(),
    )
  }

  toggleSort(): void {
    this.sortDesc = !this.sortDesc
    this.buildTimeline(this.timeline.flatMap((c) => c.events))
  }

  userName(userId: number | null): string {
    if (!userId) return ''
    const user = this.orgUsers.find((u) => u.user_id === userId)
    if (!user) return ''
    return user.first_name && user.last_name ? `${user.first_name} ${user.last_name}` : user.email
  }

  formatDuration(start: string | null, end: string | null): string {
    if (!start || !end) return ''
    const ms = new Date(end).getTime() - new Date(start).getTime()
    const s = Math.floor(ms / 1000)
    const m = Math.floor(s / 60)
    const h = Math.floor(m / 60)
    const d = Math.floor(h / 24)
    if (d) return this._transloco.translate('{{count}} days', { count: d })
    if (h) return this._transloco.translate('{{count}} hours', { count: h })
    if (m) return this._transloco.translate('{{count}} minutes', { count: m })
    return this._transloco.translate('{{count}} seconds', { count: s })
  }

  hasMeasures(scenarios: Scenario[]): boolean {
    return scenarios?.some((s) => s.measures?.length > 0)
  }

  ngOnDestroy(): void {
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }
}
