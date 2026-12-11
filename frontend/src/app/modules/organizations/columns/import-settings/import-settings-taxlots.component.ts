import { ChangeDetectionStrategy, Component, type OnInit, ViewEncapsulation } from '@angular/core'
import { ReactiveFormsModule } from '@angular/forms'
import { TranslocoPipe } from '@jsverse/transloco'
import { map, takeUntil } from 'rxjs'
import { TableContainerComponent } from '@seed/components'
import { SharedImports } from '@seed/directives'
import { MaterialImports } from '@seed/materials'
import { ImportSettingsComponent } from './import-settings.component'

@Component({
  selector: 'seed-organizations-column-import-settings-taxlots',
  templateUrl: './import-settings.component.html',
  encapsulation: ViewEncapsulation.None,
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [SharedImports, TranslocoPipe, TableContainerComponent, MaterialImports, ReactiveFormsModule],
})
export class ImportSettingsTaxLotsComponent extends ImportSettingsComponent implements OnInit {
  type = 'TaxLotState'

  ngOnInit(): void {
    this._columnService.taxLotColumns$
      .pipe(takeUntil(this._unsubscribeAll$))
      .pipe(
        map((columns) => {
          this.prepareColumns(columns)
        }),
      )
      .subscribe()
  }
}
