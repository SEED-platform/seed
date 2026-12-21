import { ChangeDetectionStrategy, Component, Input } from '@angular/core'
import { TranslocoDirective } from '@jsverse/transloco'

@Component({
  selector: 'seed-data-mapping-help',
  templateUrl: './help.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [TranslocoDirective],
})
export class HelpComponent {
  @Input() completed: Record<number, boolean>
  @Input() matchingPropertyColumnDisplayNames: string
  @Input() matchingTaxLotColumnDisplayNames: string
}
