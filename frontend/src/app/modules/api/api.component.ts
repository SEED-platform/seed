import type { AfterViewInit } from '@angular/core'
import { ChangeDetectionStrategy, Component, DOCUMENT, inject, ViewEncapsulation } from '@angular/core'
import { takeUntilDestroyed } from '@angular/core/rxjs-interop'
import { ActivatedRoute } from '@angular/router'
import { finalize, lastValueFrom, map } from 'rxjs'
import SwaggerUI from 'swagger-ui-dist/swagger-ui-es-bundle'
import { PageComponent } from '@seed/components'
import { ConfigService } from '@seed/services'
import { AuthService } from '../../core/auth'

@Component({
  selector: 'seed-api',
  templateUrl: './api.component.html',
  styleUrl: './api.component.scss',
  encapsulation: ViewEncapsulation.None,
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [PageComponent],
})
export class ApiComponent implements AfterViewInit {
  private _route = inject(ActivatedRoute)
  private _authService = inject(AuthService)
  private _configService = inject(ConfigService)
  private _rootClasses = inject(DOCUMENT).documentElement.classList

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
  }

  ngAfterViewInit(): void {
    SwaggerUI({
      dom_id: '#swagger-ui',
      spec: this._route.snapshot.data.schema as Record<string, unknown>,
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
}
