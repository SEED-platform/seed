import { TestBed } from '@angular/core/testing'
import { ActivatedRoute } from '@angular/router'
import { BehaviorSubject } from 'rxjs'
import { ConfigService } from '@seed/services'
import { AuthService } from '../../core/auth'
import { ApiComponent } from './api.component'

describe('ApiComponent', () => {
  it("shows Swagger UI's dark theme only while the page is open and the app is dark", async () => {
    const scheme$ = new BehaviorSubject('dark')
    await TestBed.configureTestingModule({
      imports: [ApiComponent],
      providers: [
        { provide: ActivatedRoute, useValue: { snapshot: { data: { schema: { openapi: '3.0.3', info: {}, paths: {} } } } } },
        { provide: AuthService, useValue: {} },
        { provide: ConfigService, useValue: { scheme$ } },
      ],
    })
      .overrideComponent(ApiComponent, { set: { imports: [], template: '<div id="swagger-ui"></div>' } })
      .compileComponents()
    const isDark = () => document.documentElement.classList.contains('dark-mode')

    const fixture = TestBed.createComponent(ApiComponent)
    expect(isDark()).toBe(true)
    scheme$.next('light')
    expect(isDark()).toBe(false)
    scheme$.next('dark')
    expect(isDark()).toBe(true)

    fixture.destroy()
    expect(isDark()).toBe(false)
  })
})
