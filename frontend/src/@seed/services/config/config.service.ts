import { inject, Injectable } from '@angular/core'
import { colorSchemeDarkBlue, colorSchemeLight, type Theme, themeAlpine } from 'ag-grid-community'
import { BehaviorSubject, combineLatest, distinctUntilChanged, map, type Observable, shareReplay } from 'rxjs'
import { MediaWatcherService } from '../media-watcher'
import { SEED_CONFIG } from './config.constants'
import type { SEEDConfig } from './config.types'

@Injectable({ providedIn: 'root' })
export class ConfigService {
  private _config = new BehaviorSubject(inject(SEED_CONFIG))
  private _mediaWatcherService = inject(MediaWatcherService)

  /** The scheme to show, which follows the system preference (including when it changes) if the scheme is set to auto */
  readonly scheme$: Observable<'dark' | 'light'> = combineLatest([
    this._config,
    this._mediaWatcherService.onMediaQueryChange$('(prefers-color-scheme: dark)'),
  ]).pipe(
    map(([{ scheme }, { matches: prefersDark }]) => {
      if (scheme !== 'auto') return scheme
      return prefersDark ? 'dark' : 'light'
    }),
    distinctUntilChanged(),
    shareReplay({ bufferSize: 1, refCount: true }),
  )

  get config$() {
    return this._config.asObservable()
  }

  set config(value: Partial<SEEDConfig>) {
    // Merge the new config over to the current config
    const config = {
      ...this._config.getValue(),
      ...value,
    }

    // Execute the observable
    this._config.next(config)
  }

  /**
   * The ag-Grid theme, with colors from the `--seed-*` tokens, which follow the light or dark scheme. The header keeps
   * Alpine's own shade of the background, so it stands out from both the rows and the page
   */
  get gridTheme$(): Observable<Theme> {
    return this.scheme$.pipe(
      map((theme) =>
        themeAlpine.withPart(theme === 'dark' ? colorSchemeDarkBlue : colorSchemeLight).withParams({
          backgroundColor: 'var(--seed-bg-card)',
          foregroundColor: 'var(--seed-text-default)',
          borderColor: 'var(--seed-border)',
          accentColor: 'var(--seed-primary)',
          oddRowBackgroundColor: { ref: 'foregroundColor', mix: 0.03 },
        }),
      ),
    )
  }
}
