import { TestBed } from '@angular/core/testing'
import { ActivatedRoute, Router } from '@angular/router'
import { of } from 'rxjs'
import { DatasetService, UserService } from '@seed/api'
import type { NavigationItem } from '@seed/components'
import { SeedNavigationService } from '@seed/components'
import { NavigationService } from './navigation.service'

describe('NavigationService organization pages', () => {
  const organizationItem = (id: string) => {
    const navigation = TestBed.runInInjectionContext(() => new NavigationService()).navigation
    const organizations = navigation.find((item) => item.id === 'organizations')
    return organizations.children.find((item) => item.id === id)
  }

  const configure = (isSuperuser: boolean) => {
    TestBed.configureTestingModule({
      providers: [
        { provide: DatasetService, useValue: { datasetCount$: of(0) } },
        { provide: SeedNavigationService, useValue: { getComponent: () => undefined } },
        { provide: Router, useValue: { url: '/organizations/agent' } },
        { provide: ActivatedRoute, useValue: {} },
        { provide: UserService, useValue: { currentUser$: of({ is_superuser: isSuperuser }) } },
      ],
    })
  }

  it('links to the organization documents of the agent, for everyone', () => {
    configure(false)
    const item: NavigationItem = organizationItem('organizations/agent')

    expect(item.title).toBe('Agent Documents')
    expect(item.link).toBe('/organizations/agent')
    expect(item.hidden).toBeUndefined()
  })

  it('links to the agent admin page only for a superuser', () => {
    configure(false)
    const hidden = organizationItem('organizations/agent-admin')
    expect(hidden.title).toBe('Agent Admin')
    expect(hidden.hidden(hidden)).toBeTrue()

    TestBed.resetTestingModule()
    configure(true)
    const shown = organizationItem('organizations/agent-admin')
    expect(shown.hidden(shown)).toBeFalse()
  })
})
