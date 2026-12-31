import { ChangeDetectionStrategy, Component, Input } from '@angular/core'
import { MaterialImports } from '@seed/materials'
import { CardComponent } from '../card'

/**
 * The card a page shows in place of a grid or list with nothing in it. Its content, if any, goes under the message: a hint, a button.
 *
 * It fills its container's width, so on a full-bleed page add `class="page-gutter"` to give it the usual page margins.
 */
@Component({
  selector: 'seed-not-found',
  templateUrl: './not-found.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [CardComponent, MaterialImports],
  host: { class: 'block' },
})
export class NotFoundComponent {
  @Input() message: string
  @Input() icon: string
}
