import { CommonModule } from '@angular/common'
import type { ElementRef, OnDestroy, OnInit } from '@angular/core'
import { ChangeDetectionStrategy, Component, inject, ViewChild } from '@angular/core'
import { ActivatedRoute } from '@angular/router'
import { TranslocoDirective } from '@jsverse/transloco'
import { Chart } from 'chart.js/auto'
import { Flow, SankeyController } from 'chartjs-chart-sankey'
import { catchError, filter, of, Subject, switchMap, take, takeUntil, tap } from 'rxjs'
import type { GroupDashboard, GroupSankeyEntry, OrgCycle } from '@seed/api'
import { GroupsService, MeterTypesService, OrganizationService } from '@seed/api'
import { CardComponent, PageComponent } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import { ConfigService } from '@seed/services'
import { GroupDetailLayoutComponent } from '../group-detail-layout.component'

Chart.register(SankeyController, Flow)

// Fuel colors are mid-tone so nodes and flows read on both light and dark cards
const SANKEY_COLORS: Record<string, string> = {
  Oil: '#a47148', // brown
  'Natural Gas': 'red',
  Coal: 'gray',
  'Fossil Fuels': '#708090', // slate gray
  Electricity: '#3b82f6', // blue
  Energy: 'orange',
}

@Component({
  selector: 'seed-group-dashboard',
  templateUrl: './dashboard.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [CardComponent, CommonModule, MaterialImports, PageComponent, TranslocoDirective],
})
export class GroupDashboardComponent implements OnDestroy, OnInit {
  @ViewChild('sankeyCanvas') sankeyCanvas: ElementRef<HTMLCanvasElement>
  private _configService = inject(ConfigService)
  private _groupsService = inject(GroupsService)
  private _meterTypesService = inject(MeterTypesService)
  private _organizationService = inject(OrganizationService)
  private _route = inject(ActivatedRoute)
  private readonly _unsubscribeAll$ = new Subject<void>()
  private _chart: Chart<'sankey'> | null = null

  groupId = parseInt(this._route.parent.snapshot.paramMap.get('groupId'))
  layout = inject(GroupDetailLayoutComponent) // parent route component; supplies breadcrumb links
  orgId: number
  cycleId: number
  cycles: OrgCycle[] = []
  dashboard: GroupDashboard | null = null
  sankeyData: GroupSankeyEntry[] = []
  meterType = ''
  meterTypes: string[] = []
  loading = true

  ngOnInit() {
    this._configService.scheme$
      .pipe(
        takeUntil(this._unsubscribeAll$),
        // The layout sets the scheme class on the body before this runs, so the theme colors are current
        tap(() => {
          this._updateChart()
        }),
      )
      .subscribe()

    this._organizationService.currentOrganization$
      .pipe(
        takeUntil(this._unsubscribeAll$),
        filter((org) => org?.org_id != null),
        take(1),
        tap(({ org_id }) => {
          this.orgId = org_id
        }),
        switchMap(() => this._organizationService.getById(this.orgId)),
        tap((org) => {
          this.cycles = org.cycles
          this.cycleId = org.cycles[0]?.cycle_id
        }),
        switchMap(() => this._meterTypesService.energyMeters$.pipe(take(1))),
        tap((energyMeters) => {
          this.meterTypes = energyMeters.map((m) => m.name)
          if (this.meterTypes.length) {
            this.meterType = this.meterTypes.find((t) => t === 'District Chilled Water') ?? this.meterTypes[0]
          }
        }),
        switchMap(() => this.loadDashboard()),
        switchMap(() => this.loadSankey()),
      )
      .subscribe()
  }

  loadDashboard() {
    this.loading = true
    return this._groupsService.getDashboard(this.orgId, this.groupId, this.cycleId).pipe(
      tap((data) => {
        this.dashboard = data
        this.loading = false
      }),
      catchError((err) => {
        console.error('Dashboard error:', err)
        this.dashboard = null
        this.loading = false
        return of(null)
      }),
    )
  }

  changeCycle(cycleId: number) {
    this.cycleId = cycleId
    this.loadDashboard()
      .pipe(switchMap(() => this.loadSankey()))
      .subscribe()
  }

  loadSankey() {
    if (!this.meterType) {
      this.sankeyData = []
      return of([])
    }
    return this._groupsService.getSankeyData(this.orgId, this.groupId, this.cycleId, this.meterType).pipe(
      tap((data) => {
        this.sankeyData = data
        setTimeout(() => {
          this._renderChart()
        })
      }),
    )
  }

  changeMeterType(meterType: string) {
    this.meterType = meterType
    this.loadSankey().subscribe()
  }

  ngOnDestroy() {
    this._chart?.destroy()
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }

  private _getColor(name: string): string {
    return SANKEY_COLORS[name] ?? 'green'
  }

  private _renderChart() {
    if (!this.sankeyCanvas?.nativeElement) return

    const chartData = this.sankeyData.filter((d) => d.flow)
    if (this._chart) {
      this._chart.destroy()
      this._chart = null
    }

    if (!chartData.length) return

    const { borderColor, labelColor } = this._themeColors()

    this._chart = new Chart(this.sankeyCanvas.nativeElement, {
      type: 'sankey',
      data: {
        datasets: [
          {
            data: chartData,
            colorFrom: ({ raw }) => this._getColor(raw.from),
            colorTo: ({ raw }) => this._getColor(raw.to),
            borderWidth: 2,
            borderColor,
            color: labelColor,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
      },
    })
  }

  /** Canvas needs concrete colors, so read the current scheme's theme tokens */
  private _themeColors() {
    const style = getComputedStyle(this.sankeyCanvas.nativeElement)
    return {
      borderColor: style.getPropertyValue('--seed-text-secondary').trim(),
      labelColor: style.getPropertyValue('--seed-text-default').trim(),
    }
  }

  private _updateChart() {
    if (!this._chart || !this.sankeyCanvas?.nativeElement) return
    const { borderColor, labelColor } = this._themeColors()
    const [dataset] = this._chart.data.datasets
    dataset.borderColor = borderColor
    dataset.color = labelColor
    this._chart.update()
  }
}
