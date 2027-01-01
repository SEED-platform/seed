import { CommonModule } from '@angular/common'
import { booleanAttribute, ChangeDetectionStrategy, Component, inject, Input, ViewEncapsulation } from '@angular/core'
import { toSignal } from '@angular/core/rxjs-interop'
import { ActivatedRoute, Router, RouterLink } from '@angular/router'
import { takeWhile } from 'rxjs'
import { SharedImports } from '@seed/directives'
import { MaterialImports } from '@seed/materials'
import { LoadingService } from '@seed/services'
import type { InventoryType } from 'app/modules/inventory'
import { DrawerService } from '../drawer'
import { InventoryTabComponent } from './inventory-tab'
import type { BreadcrumbItem, Config } from './page.types'

@Component({
  selector: 'seed-page',
  templateUrl: './page.component.html',
  imports: [CommonModule, MaterialImports, InventoryTabComponent, RouterLink, SharedImports],
  encapsulation: ViewEncapsulation.None,
  changeDetection: ChangeDetectionStrategy.Eager,
  // Fill the layout's content area (a host class, because :host styles don't apply without view encapsulation), so a
  // page's content can fill the space between the header and the footer. A header-only page (e.g., the inventory list,
  // which puts its grid after the page) stays its own height, leaving the space to its siblings.
  host: {
    class: 'flex flex-auto has-[seed-page-table-container_.table-scroll]:min-h-0 has-[>div>div>.seed-page-content:empty]:flex-none',
    '[class.min-h-0]': 'fill',
    '[class.seed-page-fill]': 'fill',
  },
})
export class PageComponent {
  @Input() config: Config
  // Wraps the content in the shared page gutter (p-6, sm:p-10) and stacks its children with gap-6. Grid and inventory pages stay full-bleed
  @Input({ transform: booleanAttribute }) padded = false
  // Fits the content between the header and the footer, for a grid or map that scrolls inside itself. Without it, a page grows
  // with its content and the whole page scrolls
  @Input({ transform: booleanAttribute }) fill = false
  private _route = inject(ActivatedRoute)
  private _router = inject(Router)
  private _drawerService = inject(DrawerService)
  type = this._route.snapshot.paramMap.get('type') as InventoryType
  // Show loading only once. A signal, so that the content also appears on OnPush pages
  readonly loading = toSignal(inject(LoadingService).show$.pipe(takeWhile((loading) => loading, true)), { requireSync: true })

  // Every page uses the compact header unless its config opts out with `dense: false`
  get dense(): boolean {
    return this.config.dense ?? true
  }

  get headerPaddingClass(): string {
    if (this.dense) return 'pt-2.5'
    return this.config.compactHeader ? 'py-3 sm:py-4' : 'py-6 sm:py-8'
  }

  get tabsPaddingBottom(): string | null {
    // Just enough room under the title row for a header action button
    if (this.dense) return '3px !important'
    return this.config.tabs ? '15px !important' : null
  }

  // The dense header has 10px top / 3px bottom padding, so nudge header buttons up 3px to sit visually centered
  get actionsClass(): string {
    return this.dense ? 'sm:relative sm:top-[-3px]' : ''
  }

  // Normalizes plain-string crumbs to items, and drops empty labels (e.g. a name that hasn't loaded yet)
  get breadcrumbs(): BreadcrumbItem[] {
    const crumbs = this.config.breadcrumbs ?? []
    return crumbs.map((crumb) => (typeof crumb === 'string' ? { label: crumb } : crumb)).filter((crumb) => Boolean(crumb.label))
  }

  get otherInventoryType(): InventoryType | undefined {
    return this.config.tabs?.find((tab) => tab !== this.type)
  }

  // Pulls the toggle up beside the breadcrumbs, but never above the header's top padding or past the edge of a small screen
  get sideNavToggleClass(): string {
    if (!this.config.sideNavToggle) return ''
    return this.dense ? '-ml-6 -mt-2.5 sm:-ml-10' : '-ml-6 -mt-3 sm:-ml-10'
  }

  get titleClass(): string {
    return this.dense ? 'text-3xl leading-8' : 'text-3xl leading-7 sm:leading-10 md:text-4xl'
  }

  toggleDrawer() {
    this._drawerService.toggle()
  }

  async toggleInventoryType(type: InventoryType) {
    // Hack to route to reload the current component
    if (type !== this.type) {
      const newUrl = this._router.url.replace(/^\/(properties|taxlots)/, `/${type}`)
      await this._router.navigateByUrl('/', { skipLocationChange: true })
      await this._router.navigateByUrl(newUrl)
    }
  }
}
