import { TestBed } from '@angular/core/testing'
import { BehaviorSubject } from 'rxjs'
import { MediaWatcherService } from '../media-watcher'
import { SEED_CONFIG } from './config.constants'
import { ConfigService } from './config.service'

describe('ConfigService scheme$', () => {
  let service: ConfigService
  let prefersDark$: BehaviorSubject<{ matches: boolean }>
  let schemes: ('dark' | 'light')[]

  beforeEach(() => {
    prefersDark$ = new BehaviorSubject({ matches: false })
    TestBed.configureTestingModule({
      providers: [
        { provide: SEED_CONFIG, useValue: { layout: 'main', scheme: 'auto' } },
        { provide: MediaWatcherService, useValue: { onMediaQueryChange$: () => prefersDark$ } },
      ],
    })
    service = TestBed.inject(ConfigService)
    schemes = []
    service.scheme$.subscribe((scheme) => schemes.push(scheme))
  })

  it('follows the device when the scheme is auto, including when the device changes', () => {
    prefersDark$.next({ matches: true })
    prefersDark$.next({ matches: false })

    expect(schemes).toEqual(['light', 'dark', 'light'])
  })

  it('ignores the device when a scheme is chosen', () => {
    service.config = { scheme: 'dark' }
    prefersDark$.next({ matches: true })
    prefersDark$.next({ matches: false })

    expect(schemes).toEqual(['light', 'dark'])
  })

  it('only emits when the scheme changes', () => {
    service.config = { layout: 'empty' }
    service.config = { scheme: 'light' }

    expect(schemes).toEqual(['light'])
  })
})
