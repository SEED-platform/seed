import type { Type } from '@angular/core'
import { TestBed } from '@angular/core/testing'
import { BehaviorSubject } from 'rxjs'
import type { Column } from '@seed/api'
import { ColumnService } from '@seed/api'
import { UploaderService } from '@seed/services/uploader/uploader.service'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { DataTypesPropertiesComponent } from './data-types-properties.component'
import { DataTypesTaxLotsComponent } from './data-types-taxlots.component'
import type { DataTypesComponent } from './data-types.component'

const column = { id: 7, display_name: 'Lot Zone', data_type: 'string', is_extra_data: true, organization_id: 1 } as Column

describe.each<[string, Type<DataTypesComponent>]>([
  ['properties', DataTypesPropertiesComponent],
  ['tax lots', DataTypesTaxLotsComponent],
])('Data types of %s', (_name, component) => {
  const render = (columns: Column[]) => {
    const columns$ = new BehaviorSubject(columns)
    TestBed.configureTestingModule({
      imports: [component, getTranslocoTestingModule()],
      providers: [
        { provide: ColumnService, useValue: { propertyColumns$: columns$, taxLotColumns$: columns$ } },
        { provide: SnackBarService, useValue: {} },
        { provide: UploaderService, useValue: {} },
      ],
    })
    const fixture = TestBed.createComponent(component)
    fixture.detectChanges()
    return fixture.nativeElement as HTMLElement
  }

  it('shows the table once the columns load', () => {
    const element = render([column])

    expect(element.querySelector('seed-page-table-container').closest('[hidden]')).toBeNull()
    expect(element.querySelector('table').textContent).toContain('Lot Zone')
    expect(element.querySelector('seed-not-found')).toBeNull()
  })

  it('says so when there are none', () => {
    const element = render([])

    expect(element.querySelector('seed-page-table-container').closest('[hidden]')).not.toBeNull()
    expect(element.querySelector('seed-not-found').textContent).toContain('No extra data columns have been created yet.')
  })
})
