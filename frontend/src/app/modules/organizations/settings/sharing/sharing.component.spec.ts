import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { provideNoopAnimations } from '@angular/platform-browser/animations'
import { provideRouter } from '@angular/router'
import { of } from 'rxjs'
import type { Organization } from '@seed/api'
import { AnalysisService, ColumnService, OrganizationService, UserService } from '@seed/api'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { SharingComponent } from './sharing.component'

describe('SharingComponent', () => {
  let fixture: ComponentFixture<SharingComponent>
  const updateSettings = vi.fn((_organization: Organization) => of({}))

  const element = () => fixture.nativeElement as HTMLElement
  const saveButton = () => Array.from(element().querySelectorAll('button')).find((button) => button.textContent.includes('Save Changes'))
  const toggle = () => {
    element().querySelector<HTMLButtonElement>('mat-slide-toggle button').click()
    fixture.detectChanges()
  }
  const enterThreshold = (value: number) => {
    fixture.componentInstance.thresholdForm.setValue({ query_threshold: value })
    fixture.detectChanges()
  }

  beforeEach(async () => {
    updateSettings.mockClear()
    await TestBed.configureTestingModule({
      imports: [SharingComponent, MatIconTestingModule, getTranslocoTestingModule()],
      providers: [
        // eslint-disable-next-line @typescript-eslint/no-deprecated -- seed-alert still animates with @angular/animations triggers
        provideNoopAnimations(),
        provideRouter([]),
        { provide: AnalysisService, useValue: { getUsedColumns: () => of([]) } },
        { provide: ColumnService, useValue: { getPropertyColumns: () => of([]), getTaxLotColumns: () => of([]) } },
        {
          provide: OrganizationService,
          useValue: {
            currentOrganization$: of({ id: 1, is_parent: true, public_feed_enabled: true }),
            getSharedFields: () => of([]),
            getQueryThreshold: () => of(10),
            updateSettings,
          },
        },
        { provide: UserService, useValue: { auth$: of({ requires_owner: true }) } },
      ],
    }).compileComponents()
    fixture = TestBed.createComponent(SharingComponent)
    fixture.detectChanges()
  })

  it('does not save an invalid threshold while the endpoints are enabled', () => {
    enterThreshold(-1)

    expect(saveButton().disabled).toBe(true)
    fixture.componentInstance.save()
    expect(updateSettings).not.toHaveBeenCalled()
  })

  it('turns the endpoints off despite an invalid threshold, keeping the saved one', () => {
    enterThreshold(-1)
    toggle()

    expect(saveButton().disabled).toBe(false)
    saveButton().click()
    expect(updateSettings).toHaveBeenCalledOnce()
    expect(updateSettings.mock.calls[0][0]).toMatchObject({ public_feed_enabled: false, query_threshold: 10 })
  })

  it('keeps a valid threshold edit when the endpoints are turned off', () => {
    enterThreshold(25)
    toggle()

    saveButton().click()
    expect(updateSettings.mock.calls[0][0]).toMatchObject({ public_feed_enabled: false, query_threshold: 25 })
  })
})
