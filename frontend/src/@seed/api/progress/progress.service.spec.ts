import { provideHttpClient } from '@angular/common/http'
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing'
import { TestBed } from '@angular/core/testing'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { ProgressService } from './progress.service'
import type { ProgressStatus } from './progress.types'

describe('ProgressService', () => {
  let http: HttpTestingController
  let statuses: ProgressStatus[]
  const complete = vi.fn().mockName('complete')
  const error = vi.fn().mockName('error')
  const alert = vi.fn().mockName('alert')

  beforeEach(() => {
    vi.useFakeTimers()
    vi.clearAllMocks()
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [provideHttpClient(), provideHttpClientTesting(), { provide: SnackBarService, useValue: { alert } }],
    })
    http = TestBed.inject(HttpTestingController)
    statuses = []
    TestBed.inject(ProgressService)
      .checkProgressLoop$('key')
      .subscribe({ next: ({ status }) => statuses.push(status), complete, error })
  })

  afterEach(() => {
    http.verify()
    vi.useRealTimers()
  })

  // Advances to the next poll and returns its request
  const nextPoll = () => {
    vi.advanceTimersByTime(750)
    return http.expectOne('/api/v3/progress/key/')
  }

  for (const status of ['success', 'warning', 'error'] as const) {
    it(`completes at the final status "${status}" rather than at 100%`, () => {
      nextPoll().flush({ status: 'running', progress: 100 })
      expect(complete).not.toHaveBeenCalled()

      nextPoll().flush({ status, progress: 100 })
      expect(statuses).toEqual(['running', status])
      expect(complete).toHaveBeenCalledTimes(1)
    })
  }

  it('keeps polling through network and server errors', () => {
    for (let i = 0; i < 20; i++) nextPoll().error(new ProgressEvent('error'))
    nextPoll().flush(null, { status: 502, statusText: 'Bad Gateway' })
    nextPoll().flush({ status: 'success', progress: 100 })

    expect(statuses).toEqual(['success'])
    expect(error).not.toHaveBeenCalled()
    expect(alert).not.toHaveBeenCalled()
  })

  it('stops for other errors, e.g., after signing out, and says so', () => {
    nextPoll().flush(null, { status: 401, statusText: 'Unauthorized' })
    expect(error).toHaveBeenCalledExactlyOnceWith(new Error('Progress check failed'))
    expect(alert).toHaveBeenCalledTimes(1)
    expect(alert.mock.lastCall[0]).toContain('Progress check failed')

    vi.advanceTimersByTime(3000)
    http.expectNone('/api/v3/progress/key/')
  })

  it('waits for responses that take longer than the polling interval', () => {
    const slow = nextPoll()
    vi.advanceTimersByTime(3000)
    http.expectNone('/api/v3/progress/key/')
    slow.flush({ status: 'success', progress: 100 })

    expect(statuses).toEqual(['success'])
  })
})
