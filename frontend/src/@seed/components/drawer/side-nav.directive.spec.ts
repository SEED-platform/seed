import { ChangeDetectionStrategy, Component, viewChild } from '@angular/core'
import { TestBed } from '@angular/core/testing'
import { MatDrawer } from '@angular/material/sidenav'
import { NavigationEnd, Router } from '@angular/router'
import { BehaviorSubject, Subject } from 'rxjs'
import { MaterialImports } from '@seed/materials'
import { MediaWatcherService } from '@seed/services'
import { DrawerService } from './drawer.service'
import { SideNavDirective } from './side-nav.directive'

@Component({
  selector: 'seed-side-nav-test',
  template: '<mat-drawer-container><mat-drawer seedSideNav></mat-drawer></mat-drawer-container>',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [MaterialImports, SideNavDirective],
})
class SideNavTestComponent {
  readonly drawer = viewChild.required(MatDrawer)
}

const phone = { matchingAliases: [] as string[], matchingQueries: {} }
const desktop = { matchingAliases: ['sm', 'md'], matchingQueries: {} }
const largeDesktop = { matchingAliases: ['sm', 'md', 'lg'], matchingQueries: {} }

describe('SideNavDirective', () => {
  const setup = (screen: typeof phone) => {
    const onMediaChange$ = new BehaviorSubject(screen)
    const events = new Subject<NavigationEnd>()
    TestBed.configureTestingModule({
      providers: [
        { provide: MediaWatcherService, useValue: { onMediaChange$ } },
        { provide: Router, useValue: { events } },
      ],
    })
    const fixture = TestBed.createComponent(SideNavTestComponent)
    fixture.detectChanges()
    const drawer = fixture.componentInstance.drawer()
    return {
      navigate: () => {
        events.next(new NavigationEnd(1, '', ''))
      },
      resize: (size: typeof phone) => {
        onMediaChange$.next(size)
      },
      state: () => [drawer.mode, drawer.opened],
      toggle: () => {
        TestBed.inject(DrawerService).toggle()
      },
    }
  }

  it('starts closed on a small screen, and closes again once a page is chosen', () => {
    const { navigate, state, toggle } = setup(phone)
    expect(state()).toEqual(['over', false])

    toggle()
    expect(state()).toEqual(['over', true])

    navigate()
    expect(state()).toEqual(['over', false])
  })

  it('starts open beside the page on a wide screen, and stays as the user leaves it', () => {
    const { navigate, resize, state, toggle } = setup(desktop)
    expect(state()).toEqual(['side', true])

    navigate()
    expect(state()).toEqual(['side', true])

    toggle()
    resize(largeDesktop)
    expect(state()).toEqual(['side', false])
  })

  it('follows the screen when it becomes small or wide', () => {
    const { resize, state } = setup(desktop)

    resize(phone)
    expect(state()).toEqual(['over', false])

    resize(desktop)
    expect(state()).toEqual(['side', true])
  })
})
