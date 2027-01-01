import { Directive, inject } from '@angular/core'
import { takeUntilDestroyed } from '@angular/core/rxjs-interop'
import { MatDrawer } from '@angular/material/sidenav'
import { NavigationEnd, Router } from '@angular/router'
import { distinctUntilChanged, filter, map } from 'rxjs'
import { MediaWatcherService } from '@seed/services'
import { DrawerService } from './drawer.service'

/**
 * The left nav of a section, which the page header's `sideNavToggle` button shows and hides. It starts open beside the
 * page on a wide screen, and closed on a small one, where it opens over the page and closes once a page is chosen.
 */
@Directive({
  selector: 'mat-drawer[seedSideNav]',
  host: { class: 'flex w-60 min-w-60' },
})
export class SideNavDirective {
  constructor() {
    const drawer = inject(MatDrawer)
    inject(DrawerService).setDrawer(drawer)

    inject(MediaWatcherService)
      .onMediaChange$.pipe(
        map(({ matchingAliases }) => matchingAliases.includes('md')),
        distinctUntilChanged(),
        takeUntilDestroyed(),
      )
      .subscribe((isWide) => {
        drawer.mode = isWide ? 'side' : 'over'
        drawer.opened = isWide
      })

    inject(Router)
      .events.pipe(
        filter((event) => event instanceof NavigationEnd && drawer.mode === 'over'),
        takeUntilDestroyed(),
      )
      .subscribe(() => {
        void drawer.close()
      })
  }
}
