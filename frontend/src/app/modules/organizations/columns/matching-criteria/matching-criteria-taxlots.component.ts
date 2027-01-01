import { CommonModule } from '@angular/common'
import { ChangeDetectionStrategy, Component, type OnInit, ViewEncapsulation } from '@angular/core'
import { FormsModule, ReactiveFormsModule } from '@angular/forms'
import { AgGridAngular } from 'ag-grid-angular'
import { combineLatest, takeUntil } from 'rxjs'
import { ActionButtonComponent, CardComponent } from '@seed/components'
import { SharedImports } from '@seed/directives'
import { MaterialImports } from '@seed/materials'
import { MatchingCriteriaComponent } from './matching-criteria.component'

@Component({
  selector: 'seed-organizations-column-matching-criteria-taxlots',
  templateUrl: './matching-criteria.component.html',
  encapsulation: ViewEncapsulation.None,
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [ActionButtonComponent, AgGridAngular, CardComponent, CommonModule, FormsModule, MaterialImports, ReactiveFormsModule, SharedImports],
})
export class MatchingCriteriaTaxlotsComponent extends MatchingCriteriaComponent implements OnInit {
  ngOnInit(): void {
    combineLatest([this._columnService.taxLotColumns$, this._organizationService.currentOrganization$])
      .pipe(takeUntil(this._unsubscribeAll$))
      .subscribe(([columns, organization]) => {
        this.organization = organization
        this.populateMatchingColumns(columns)
      })
  }
}
