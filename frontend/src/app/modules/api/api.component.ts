import type { AfterViewInit } from '@angular/core'
import { ChangeDetectionStrategy, Component, DestroyRef, DOCUMENT, ElementRef, inject, signal, viewChild, ViewEncapsulation } from '@angular/core'
import { takeUntilDestroyed } from '@angular/core/rxjs-interop'
import { FormControl, ReactiveFormsModule } from '@angular/forms'
import { ActivatedRoute, NavigationEnd, Router } from '@angular/router'
import { debounceTime, distinctUntilChanged, filter, finalize, lastValueFrom, map } from 'rxjs'
import type { SwaggerUISystem } from 'swagger-ui-dist/swagger-ui-es-bundle'
import SwaggerUI from 'swagger-ui-dist/swagger-ui-es-bundle'
import type { NavigationItem } from '@seed/components'
import { NotFoundComponent, PageComponent, SideNavDirective, VerticalNavigationComponent } from '@seed/components'
import { SharedImports } from '@seed/directives'
import { MaterialImports } from '@seed/materials'
import { ConfigService } from '@seed/services'
import { exactMatchOptions } from '@seed/utils'
import { AuthService } from '../../core/auth'

@Component({
  selector: 'seed-api',
  templateUrl: './api.component.html',
  styleUrl: './api.component.scss',
  encapsulation: ViewEncapsulation.None,
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [MaterialImports, NotFoundComponent, PageComponent, ReactiveFormsModule, SharedImports, SideNavDirective, VerticalNavigationComponent],
})
export class ApiComponent implements AfterViewInit {
  private _route = inject(ActivatedRoute)
  private _authService = inject(AuthService)
  private _configService = inject(ConfigService)
  private _destroyRef = inject(DestroyRef)
  private _element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement
  private _router = inject(Router)
  private _rootClasses = inject(DOCUMENT).documentElement.classList

  private _swagger: SwaggerUISystem
  private readonly _endpoints = viewChild<ElementRef<HTMLElement>>('endpoints')
  readonly filterControl = new FormControl('', { nonNullable: true })
  // The filter in effect, a moment after typing stops
  readonly filterText = signal('')
  // The left nav: one link per resource (a tag in the schema) whose endpoints Swagger UI shows
  readonly resources = signal<NavigationItem[]>([])

  constructor() {
    // Swagger UI has its own dark theme which it shows while the root element has this class
    this._configService.scheme$
      .pipe(
        takeUntilDestroyed(),
        finalize(() => {
          this._rootClasses.remove('dark-mode')
        }),
      )
      .subscribe((scheme) => {
        this._rootClasses.toggle('dark-mode', scheme === 'dark')
      })

    // A resource's link is its URL fragment. Clicking the current one again also ends a navigation, and so scrolls back to it
    this._router.events
      .pipe(
        filter((event) => event instanceof NavigationEnd),
        takeUntilDestroyed(),
      )
      .subscribe(() => {
        this._showResource()
      })

    this.filterControl.valueChanges
      .pipe(
        debounceTime(300),
        map((value) => value.trim()),
        distinctUntilChanged(),
        takeUntilDestroyed(),
      )
      .subscribe((text) => {
        this._filter(text)
      })
  }

  ngAfterViewInit(): void {
    this._swagger = SwaggerUI({
      dom_id: '#swagger-ui',
      spec: this._route.snapshot.data.schema as Record<string, unknown>,
      onComplete: () => {
        this._setResources()
        this._showResourceOnceDrawn()
      },
      requestInterceptor: (request) => {
        return lastValueFrom(
          this._authService.isAuthenticated().pipe(
            map((isAuthenticated) => {
              if (isAuthenticated) {
                request.headers = {
                  ...(request.headers as Record<string, string>),
                  Authorization: `Bearer ${this._authService.accessToken}`,
                }
                return request
              } else {
                this._authService.signOut()
                location.reload()
              }
            }),
          ),
        )
      },
    })
  }

  // Keeps the endpoints whose resource or path has the text, and the resources that still have any
  private _filter(text: string): void {
    const { layoutActions } = this._swagger
    // Swagger UI keeps a resource chosen in a short list, and would scroll to it once the list is long
    layoutActions.clearScrollToVirtualizedOperation()
    layoutActions.updateFilter(text || false)
    this.filterText.set(text)
    this._setResources()
    // A match in a collapsed resource would be missed
    if (text) for (const { fragment } of this.resources()) layoutActions.show(['operations-tag', fragment], true)
    this._endpoints()?.nativeElement.scrollTo({ top: 0 })
  }

  private _setResources(): void {
    const tags = this._swagger.specSelectors.taggedOperations().keySeq().toArray()
    this.resources.set(
      tags.map((tag) => ({
        id: `api-documentation/${tag}`,
        title: tag,
        translate: false,
        type: 'basic',
        link: '/api-documentation',
        fragment: tag,
        isActiveMatchOptions: { ...exactMatchOptions, fragment: 'exact' },
      })),
    )
  }

  // For opening the page at a resource: Swagger UI has loaded the schema, but only draws it, and can only scroll it, a moment later
  private _showResourceOnceDrawn(): void {
    const observer = new MutationObserver(() => {
      if (!this._element.querySelector('.opblock-tag')) return
      observer.disconnect()
      requestAnimationFrame(() => {
        this._showResource()
      })
    })
    observer.observe(this._element, { childList: true, subtree: true })
    this._destroyRef.onDestroy(() => {
      observer.disconnect()
    })
  }

  // Scrolls to the resource in the URL, opening it if it's collapsed
  private _showResource(): void {
    // The app lowercases the URLs it opens
    const fragment = this._route.snapshot.fragment?.toLowerCase()
    const tag = this.resources().find((resource) => resource.fragment.toLowerCase() === fragment)?.fragment
    if (!tag) return

    const { layoutActions } = this._swagger
    layoutActions.show(['operations-tag', tag], true)
    // Swagger UI draws a short list in full, which it can't scroll to a resource
    const headings = this._element.querySelectorAll<HTMLElement>('.opblock-tag')
    Array.from(headings)
      .find((heading) => heading.dataset.tag === tag)
      ?.scrollIntoView()
    // It draws only the part of a long one that's in view, which the resource may be outside of
    layoutActions.scrollToVirtualizedOperation(['operations-tag', tag])
  }
}
