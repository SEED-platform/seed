import { NO_ERRORS_SCHEMA } from '@angular/core'
import { TestBed } from '@angular/core/testing'
import { MatDialog } from '@angular/material/dialog'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { ActivatedRoute, Router } from '@angular/router'
import { TranslocoPipe } from '@jsverse/transloco'
import { NEVER, Subject } from 'rxjs'
import { ConfigService, OrganizationService, VersionService } from '@seed/api'
import { SeedNavigationService } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import { MediaWatcherService } from '@seed/services'
import { NavigationService } from 'app/core/navigation/navigation.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { CreateOrganizationModalComponent } from 'app/layout/common/create-organization-modal/create-organization-modal.component'
import { MainLayoutComponent } from './main.component'

describe('MainLayoutComponent', () => {
  it('clears nav hover when collapsing and expands on the next click', () => {
    let hovered = true
    const handleMouseLeave = vi
      .fn()
      .mockName('handleMouseLeave')
      .mockImplementation(() => {
        hovered = false
      })

    TestBed.configureTestingModule({
      providers: [
        { provide: MediaWatcherService, useValue: { onMediaChange$: NEVER } },
        { provide: NavigationService, useValue: { getNavigation: () => [] } },
        { provide: SeedNavigationService, useValue: { getComponent: () => ({ handleMouseLeave }) } },
        { provide: VersionService, useValue: { version$: NEVER } },
        { provide: ConfigService, useValue: { config$: NEVER } },
        { provide: OrganizationService, useValue: { organizations$: NEVER } },
        { provide: Router, useValue: { events: NEVER } },
        { provide: ActivatedRoute, useValue: {} },
      ],
    })

    const component = TestBed.runInInjectionContext(() => new MainLayoutComponent())
    component.navigationAppearance = 'default'
    component.toggleNavigationAppearance()
    expect(component.navigationAppearance).toBe('dense')
    expect(hovered).toBe(false)
    expect(handleMouseLeave).toHaveBeenCalledTimes(1)

    component.toggleNavigationAppearance()
    expect(component.navigationAppearance).toBe('default')
    expect(handleMouseLeave).toHaveBeenCalledTimes(1)
  })

  it('links to the legacy UI through Django, which remembers the choice', () => {
    TestBed.configureTestingModule({
      imports: [MatIconTestingModule, getTranslocoTestingModule()],
      providers: [
        { provide: MediaWatcherService, useValue: { onMediaChange$: NEVER } },
        { provide: NavigationService, useValue: { getNavigation: () => [] } },
        { provide: VersionService, useValue: { version$: NEVER } },
        { provide: ConfigService, useValue: { config$: NEVER } },
        { provide: OrganizationService, useValue: { organizations$: NEVER } },
        { provide: Router, useValue: { events: NEVER } },
        { provide: ActivatedRoute, useValue: {} },
      ],
    }).overrideComponent(MainLayoutComponent, {
      set: { imports: [MaterialImports, TranslocoPipe], schemas: [NO_ERRORS_SCHEMA] },
    })

    const fixture = TestBed.createComponent(MainLayoutComponent)
    fixture.detectChanges()

    const link = (fixture.nativeElement as HTMLElement).querySelector('a[href="/switch-ui/legacy/"]')
    expect(link?.textContent).toContain('Switch to Legacy UI')
  })

  it('asks users without an organization to create one, once', () => {
    const organizations$ = new Subject<unknown[]>()
    const close = vi.fn().mockName('close')
    const open = vi
      .fn()
      .mockName('open')
      .mockReturnValue({ afterClosed: () => NEVER, close })
    TestBed.configureTestingModule({
      providers: [
        { provide: MediaWatcherService, useValue: { onMediaChange$: NEVER } },
        { provide: NavigationService, useValue: { getNavigation: () => [] } },
        { provide: VersionService, useValue: { version$: NEVER } },
        { provide: ConfigService, useValue: { config$: NEVER } },
        { provide: OrganizationService, useValue: { organizations$ } },
        { provide: MatDialog, useValue: { open } },
        { provide: Router, useValue: { events: NEVER } },
        { provide: ActivatedRoute, useValue: {} },
      ],
    })
    const component = TestBed.runInInjectionContext(() => new MainLayoutComponent())
    component.ngOnInit()

    organizations$.next([{ id: 1 }])
    expect(open).not.toHaveBeenCalled()

    organizations$.next([])
    organizations$.next([])
    expect(open).toHaveBeenCalledExactlyOnceWith(
      CreateOrganizationModalComponent,
      // Neither Escape nor the browser's Back button closes it
      expect.objectContaining({ ariaLabelledBy: 'create-organization-title', closeOnNavigation: false, disableClose: true }),
    )

    // E.g., after signing out
    expect(close).not.toHaveBeenCalled()
    component.ngOnDestroy()
    expect(close).toHaveBeenCalledTimes(1)
  })
})
