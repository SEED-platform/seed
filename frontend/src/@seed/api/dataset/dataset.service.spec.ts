import { HttpClient } from '@angular/common/http'
import { TestBed } from '@angular/core/testing'
import { NEVER, of, throwError } from 'rxjs'
import { ErrorService } from '@seed/services'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { UserService } from '../user'
import { DatasetService } from './dataset.service'
import type { ListDatasetsResponse } from './dataset.types'

describe('DatasetService', () => {
  it('clears the list error after a later request succeeds', () => {
    const get = vi
      .fn()
      .mockName('get')
      .mockReturnValueOnce(throwError(() => new Error('500')))
      .mockReturnValueOnce(of({ datasets: [] } as ListDatasetsResponse))
    TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
      providers: [
        { provide: HttpClient, useValue: { get } },
        { provide: ErrorService, useValue: {} },
        { provide: SnackBarService, useValue: {} },
        { provide: UserService, useValue: { currentOrganizationId$: NEVER } },
      ],
    })
    const service = TestBed.inject(DatasetService)
    let loadError = false
    service.datasetsLoadError$.subscribe((value) => (loadError = value))

    service.list(1).subscribe()
    expect(loadError).toBe(true)

    service.list(1).subscribe()
    expect(loadError).toBe(false)
  })
})
