import { NgClass } from '@angular/common'
import { ChangeDetectionStrategy, Component, Input } from '@angular/core'

@Component({
  selector: 'seed-page-table-container',
  templateUrl: './table-container.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [NgClass],
})
export class TableContainerComponent {
  // Drop the top padding when the container already sits in a padded area (e.g. a tab panel)
  @Input() flushTop = false
}
