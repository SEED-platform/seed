import { ChangeDetectionStrategy, Component, Input } from '@angular/core'
import { CardComponent } from '../../card'

/**
 * A centered flush seed-card (max-w-(--breakpoint-xl)) with a single 24px inset, for a page's table or form.
 * Put it in a padded page (`<seed-page padded>`) or another `page-gutter` area, which provides the space around it.
 */
@Component({
  selector: 'seed-page-table-container',
  templateUrl: './table-container.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [CardComponent],
  host: {
    // Transitional until the page migrations: outside a page-gutter area the container adds the gutter itself, unless the
    // deprecated flushTop says its parent is already padded. Inside a page-gutter area it adds none.
    // Holding a table-scroll table, it fits the table but shrinks to the rest of the page, so a long table scrolls inside the card
    class: 'flex flex-col in-[.page-gutter]:p-0 has-[.table-scroll]:min-h-0',
    '[class.page-gutter]': '!flushTop',
  },
})
export class TableContainerComponent {
  /** @deprecated No-op inside a page-gutter area. Transitional until the page migrations, which drop the attribute */
  @Input() flushTop = false
}
