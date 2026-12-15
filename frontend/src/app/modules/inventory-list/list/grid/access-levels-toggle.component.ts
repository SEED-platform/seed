import { ChangeDetectionStrategy, Component, EventEmitter, Input, Output } from '@angular/core'
import { TranslocoDirective } from '@jsverse/transloco'
import { MaterialImports } from '@seed/materials'

/*
 * Shows or hides the list's access level columns. While they are hidden it is a filled button with the number of levels,
 * so it is clear there are more columns to see; the access level names are in its tooltip.
 */
@Component({
  selector: 'seed-access-levels-toggle',
  templateUrl: './access-levels-toggle.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [MaterialImports, TranslocoDirective],
  host: { class: 'shrink-0' },
})
export class AccessLevelsToggleComponent {
  // The access level columns, which exclude the organization's root level
  @Input() names: string[] = []
  @Input() shown = true
  @Output() toggled = new EventEmitter<void>()
}
