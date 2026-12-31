import { TestBed } from '@angular/core/testing'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { provideNoopAnimations } from '@angular/platform-browser/animations'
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
        { provide: MAT_DIALOG_DATA, useValue: { orgId: 1, cycleId: 1 } },
        { provide: MatDialogRef, useValue: { afterOpened: () => EMPTY } },
        { provide: SnackBarService, useValue: { success: vi.fn() } },
        { provide: UploaderService, useValue: uploaderService },
      ],
    }).compileComponents()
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
    return (fixture.nativeElement as HTMLElement).querySelector('seed-alert')?.textContent
  }

  it('lists the readings that were skipped because of their unit', async () => {
    const alert = await importMeters({ skipped_type_units: [{ type: 'Natural Gas', unit: 'furlongs', count: 12 }] })

    expect(alert).toContain('Natural Gas, furlongs: 12')
  })

  it('shows no warning when nothing was skipped', async () => {
    expect(await importMeters({ skipped_type_units: [] })).toBeUndefined()
  })
})
