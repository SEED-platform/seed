import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { ActivatedRoute, NavigationEnd, Router } from '@angular/router'
import { BehaviorSubject, Subject } from 'rxjs'
import { ConfigService } from '@seed/services'
import { AuthService } from '../../core/auth'
import { ApiComponent } from './api.component'

describe('ApiComponent', () => {
  it("shows Swagger UI's dark theme only while the page is open and the app is dark", async () => {
    const scheme$ = new BehaviorSubject('dark')
    await TestBed.configureTestingModule({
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

  describe('resources', () => {
    let element: HTMLElement
    let fixture: ComponentFixture<ApiComponent>
    let snapshot: { data: unknown; fragment: string | null }
    let events$: Subject<NavigationEnd>

    const heading = (tag: string) => element.querySelector<HTMLElement>(`.opblock-tag[data-tag="${tag}"]`)
    const paths = () => Array.from(element.querySelectorAll<HTMLElement>('.opblock-summary-path')).map(({ dataset }) => dataset.path)
    const resources = () => fixture.componentInstance.resources().map(({ title, fragment }) => [title, fragment])
    const filter = (text: string) => {
      fixture.componentInstance.filterControl.setValue(text)
    }

    beforeEach(async () => {
      const operation = (tag: string) => ({ get: { tags: [tag], responses: {} } })
      const paths = { '/b/': operation('TaxLots'), '/b/history/': operation('TaxLots'), '/a/': operation('analyses') }
      snapshot = { data: { schema: { openapi: '3.0.3', info: {}, paths } }, fragment: null }
      events$ = new Subject()
      await TestBed.configureTestingModule({
        providers: [
          { provide: ActivatedRoute, useValue: { snapshot } },
          { provide: AuthService, useValue: {} },
          { provide: ConfigService, useValue: { scheme$: new BehaviorSubject('light') } },
          { provide: Router, useValue: { events: events$ } },
        ],
      })
        .overrideComponent(ApiComponent, { set: { imports: [], template: '<div id="swagger-ui"></div>' } })
        .compileComponents()
      fixture = TestBed.createComponent(ApiComponent)
      // Swagger UI looks for its element in the document
      element = fixture.nativeElement as HTMLElement
      document.body.append(element)
      fixture.detectChanges()
      await vi.waitFor(() => {
        expect(heading('TaxLots')).not.toBeNull()
      }, 4000)
    })

    it('lists the ones that Swagger UI shows, and opens and scrolls to the one in the URL', async () => {
      expect(resources()).toEqual([
        ['TaxLots', 'TaxLots'],
        ['analyses', 'analyses'],
      ])

      heading('TaxLots').click()
      await vi.waitFor(() => {
        expect(heading('TaxLots').dataset.isOpen).toBe('false')
      })
      // jsdom has no scrollIntoView
      const scrollIntoView = vi.fn()
      heading('TaxLots').scrollIntoView = scrollIntoView
      snapshot.fragment = 'taxlots'
      events$.next(new NavigationEnd(1, '', ''))

      expect(scrollIntoView).toHaveBeenCalledOnce()
      await vi.waitFor(() => {
        expect(heading('TaxLots').dataset.isOpen).toBe('true')
      })
    })

    it('filters the endpoints and the nav by resource or path', async () => {
      heading('TaxLots').click()
      await vi.waitFor(() => {
        expect(paths()).toEqual(['/a/'])
      })

      // Opens the collapsed resource that the match is in
      filter(' History ')
      await vi.waitFor(() => {
        expect(paths()).toEqual(['/b/history/'])
      })
      expect(resources()).toEqual([['TaxLots', 'TaxLots']])

      filter('taxlots')
      await vi.waitFor(() => {
        expect(paths()).toEqual(['/b/', '/b/history/'])
      })

      filter('nothing')
      await vi.waitFor(() => {
        expect(resources()).toEqual([])
      })

      filter('')
      await vi.waitFor(() => {
        expect(paths()).toEqual(['/b/', '/b/history/', '/a/'])
      })
      expect(resources()).toHaveLength(2)
    })
  })
})
