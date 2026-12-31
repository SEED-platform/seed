import { TestBed } from '@angular/core/testing'
import { of } from 'rxjs'
import type { SensorReading, SensorUsage } from '@seed/api'
import { SensorService } from '@seed/api'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { SensorReadingsGridComponent } from './sensor-readings-grid.component'

describe('SensorReadingsGridComponent', () => {
  const usage = (readings: SensorReading[]) =>
    ({ column_defs: [{ field: 'timestamp' }], pagination: {}, readings }) as unknown as SensorUsage

  const setup = async (readings: SensorReading[]) => {
    await TestBed.configureTestingModule({
      imports: [SensorReadingsGridComponent, getTranslocoTestingModule()],
      providers: [{ provide: SensorService, useValue: {} }],
    }).compileComponents()

    const fixture = TestBed.createComponent(SensorReadingsGridComponent)
    fixture.componentRef.setInput('gridTheme$', of(null))
    fixture.componentRef.setInput('usage', usage(readings))
    fixture.detectChanges()
    return fixture
  }

  it('hides the card when there are no readings and no filters', async () => {
    const fixture = await setup([])
    const element = fixture.nativeElement as HTMLElement

    expect(element.textContent.trim()).toBe('')
  })

  it('keeps the card and its filters when the filters leave no readings', async () => {
    const fixture = await setup([{ timestamp: '2024-01-01 00:00:00' }])
    const element = fixture.nativeElement as HTMLElement
    const occupiedHoursOnlyChange = vi.fn()
    fixture.componentInstance.occupiedHoursOnlyChange.subscribe(occupiedHoursOnlyChange)

    expect(element.textContent).not.toContain('No Readings Found')

    element.querySelector<HTMLInputElement>('mat-checkbox input').click()
    fixture.detectChanges()
    expect(occupiedHoursOnlyChange).toHaveBeenCalledExactlyOnceWith(true)

    fixture.componentRef.setInput('usage', usage([]))
    fixture.detectChanges()

    expect(element.textContent).toContain('Occupied Hours only')
    expect(element.querySelector('mat-select')).not.toBeNull()
    expect(element.textContent).toContain('No Readings Found')
    expect(element.querySelector('ag-grid-angular')).toBeNull()
  })
})
