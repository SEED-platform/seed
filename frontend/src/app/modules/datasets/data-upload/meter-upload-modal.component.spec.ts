import { LiveAnnouncer } from '@angular/cdk/a11y'
import { CUSTOM_ELEMENTS_SCHEMA } from '@angular/core'
import { TestBed } from '@angular/core/testing'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { provideNoopAnimations } from '@angular/platform-browser/animations'
import { AgGridAngular } from 'ag-grid-angular'
import { EMPTY, of } from 'rxjs'
import type { ProgressResponse } from '@seed/api'
import { DatasetService } from '@seed/api'
import { ConfigService } from '@seed/services'
import { UploaderService } from '@seed/services/uploader/uploader.service'
import type { CheckProgressLoopParams } from '@seed/services/uploader/uploader.types'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { MeterDataUploadModalComponent } from './meter-upload-modal.component'

describe('MeterDataUploadModalComponent', () => {
  const importMeters = async (progress: Partial<ProgressResponse>) => {
    const announce = vi.fn()
    const success = vi.fn()
    const uploaderService = {
      defaultProgressBarObj: { message: [] },
      saveRawData: () => of({ progress_key: 'key' }),
      checkProgressLoop: ({ successFn }: CheckProgressLoopParams) => {
        successFn(progress as ProgressResponse)
        return of(progress)
      },
    }
    await TestBed.configureTestingModule({
      imports: [MeterDataUploadModalComponent, getTranslocoTestingModule()],
      providers: [
        // eslint-disable-next-line @typescript-eslint/no-deprecated -- seed-alert still animates with @angular/animations triggers
        provideNoopAnimations(),
        { provide: ConfigService, useValue: { gridTheme$: of(null) } },
        { provide: DatasetService, useValue: {} },
        { provide: LiveAnnouncer, useValue: { announce } },
        { provide: MAT_DIALOG_DATA, useValue: { orgId: 1, cycleId: 1 } },
        { provide: MatDialogRef, useValue: { afterOpened: () => EMPTY } },
        { provide: SnackBarService, useValue: { success } },
        { provide: UploaderService, useValue: uploaderService },
      ],
    })
      // whenStable() waits on the real grids: about 1 s locally, over 5 s in CI
      .overrideComponent(MeterDataUploadModalComponent, {
        remove: { imports: [AgGridAngular] },
        add: { schemas: [CUSTOM_ELEMENTS_SCHEMA] },
      })
      .compileComponents()
    const fixture = TestBed.createComponent(MeterDataUploadModalComponent)
    const component = fixture.componentInstance
    fixture.detectChanges()
    await fixture.whenStable() // the template renders once the translations have loaded
    fixture.detectChanges()
    component.completed = { 1: true, 2: true, 3: true }
    component.stepper.linear = false
    component.stepper.selectedIndex = 2
    component.step3()
    component.stepper.selectedIndex = 3
    fixture.detectChanges()
    await vi.waitFor(() => {
      expect(success).toHaveBeenCalled()
    }) // the review step opens in a timeout
    return { announce, alert: (fixture.nativeElement as HTMLElement).querySelector('seed-alert'), title: component.readingGridTitle }
  }

  it('lists the readings that were skipped because of their unit', async () => {
    const { alert, announce } = await importMeters({ skipped_type_units: [{ type: 'Natural Gas', unit: 'furlongs', count: 12 }] })

    expect(alert?.textContent).toContain('Natural Gas, furlongs: 12')
    expect(announce).toHaveBeenCalledWith(expect.stringContaining('Some readings were not imported'), 'assertive')
  })

  it('shows no warning when nothing was skipped', async () => {
    const { alert, announce } = await importMeters({ skipped_type_units: [] })

    expect(alert).toBeNull()
    expect(announce).not.toHaveBeenCalled()
  })

  it('does not claim a meter was imported when every reading was skipped', async () => {
    const { title } = await importMeters({ skipped_type_units: [{ type: 'Natural Gas', unit: 'furlongs', count: 12 }] })

    expect(title).toBe('No Meters Found')
  })
})
