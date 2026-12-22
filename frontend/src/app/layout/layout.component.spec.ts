import { OverlayContainer } from '@angular/cdk/overlay'
import { TestBed } from '@angular/core/testing'
import { provideRouter } from '@angular/router'
import { of, Subject } from 'rxjs'
import type { CurrentUser } from '@seed/api'
import { UserService, VersionService } from '@seed/api'
import type { Scheme } from '@seed/services'
import { ConfigService, MediaWatcherService } from '@seed/services'
import { SEED_CONFIG } from '@seed/services/config/config.constants'
import { LayoutComponent } from './layout.component'

describe('LayoutComponent', () => {
  let currentUser$: Subject<CurrentUser>

  const loadUser = (id: number, color_scheme: Scheme, settings = {}) => {
    currentUser$.next({ id, color_scheme, settings } as CurrentUser)
  }
  const bodyScheme = () => ['light', 'dark'].filter((scheme) => document.body.classList.contains(scheme))

  beforeEach(async () => {
    currentUser$ = new Subject<CurrentUser>()

    await TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        { provide: SEED_CONFIG, useValue: { layout: 'main', scheme: 'auto', theme: 'theme-default' } },
        { provide: MediaWatcherService, useValue: { onMediaQueryChange$: () => of({ matches: true }) } },
        { provide: UserService, useValue: { currentUser$ } },
        { provide: VersionService, useValue: { version$: of() } },
      ],
    })
      .overrideComponent(LayoutComponent, { set: { template: '', imports: [] } })
      .compileComponents()

    TestBed.createComponent(LayoutComponent).detectChanges()
  })

  it("applies the user's color scheme, and not one left in their organization settings", () => {
    loadUser(1, 'light', { colorScheme: 'dark' })

    expect(bodyScheme()).toEqual(['light'])
  })

  it("follows the device's color scheme when the user's is Auto", () => {
    loadUser(1, 'light')
    loadUser(2, 'auto')

    expect(bodyScheme()).toEqual(['dark'])
  })

  it('keeps a newly saved scheme when the user is refreshed by a response that still has the old one', () => {
    loadUser(1, 'light')
    TestBed.inject(ConfigService).config = { scheme: 'dark' } // as the Display page does

    loadUser(1, 'light')
    expect(bodyScheme()).toEqual(['dark'])
  })

  it('sets the scheme and theme on the body only, which overlays inherit', () => {
    loadUser(1, 'dark')

    expect(document.body.classList).toContain('theme-default')
    const overlayClasses = Array.from(TestBed.inject(OverlayContainer).getContainerElement().classList)
    expect(overlayClasses.filter((className) => ['light', 'dark'].includes(className) || className.startsWith('theme-'))).toEqual([])
  })
})
