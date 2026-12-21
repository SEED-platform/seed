import { TestBed } from '@angular/core/testing'
import { of, ReplaySubject } from 'rxjs'
import type { UserAuth } from '@seed/api'
import { ConfigService, UserService } from '@seed/api'
import { SeedNavigationService } from '@seed/components'
import { SettingsComponent } from './settings.component'

describe('SettingsComponent', () => {
  it('only shows Maintenance to owners of the current organization', () => {
    const auth$ = new ReplaySubject<UserAuth>(1)
    const refresh = vi.fn().mockName('refresh')
    TestBed.configureTestingModule({
      providers: [
        { provide: ConfigService, useValue: { config$: of({ integrations: { salesforce: true } }) } },
        { provide: SeedNavigationService, useValue: { getComponent: (name: string) => (name === 'settingsNavigation' ? { refresh } : undefined) } },
        { provide: UserService, useValue: { auth$ } },
      ],
    })
    const component = TestBed.runInInjectionContext(() => new SettingsComponent())
    const isHidden = () => {
      const item = component.settingsNavigationMenu[0].children.find(({ id }) => id === 'organizations/settings/maintenance')
      return item.hidden(item)
    }

    component.ngOnInit()
    expect(isHidden()).toBe(true)

    auth$.next({ requires_owner: true })
    expect(isHidden()).toBe(false)

    // e.g., after switching to an organization that the user doesn't own
    auth$.next({ requires_owner: false })
    expect(isHidden()).toBe(true)
    expect(refresh).toHaveBeenCalledTimes(2)
    component.ngOnDestroy()
  })
})
