import { booleanAttribute, ChangeDetectionStrategy, Component, HostBinding, input, ViewEncapsulation } from '@angular/core'
import { Animations } from '@seed/animations'
import type { CardFace } from '@seed/components'
import { MaterialImports } from '@seed/materials'

/**
 * The single boxed surface (Fuse card): `bg-card rounded-2xl shadow-sm`, with an optional header, a padded body, and a footer.
 *
 * ```html
 * <seed-card [title]="t('Members')" [subtitle]="t('Everyone in this organization')" titleIcon="fa-solid:users">
 *   <!-- Text or stroked button actions: the slot element is the flex container (flex shrink-0 items-center gap-2) -->
 *   <div seedCardActions><button mat-stroked-button>...</button></div>
 *   <!-- A lone icon-button action instead sits in a `-mt-2 -mr-3` wrapper, so its state layer lines up with the title -->
 *   <div class="-mt-2 -mr-3" seedCardActions><button mat-icon-button>...</button></div>
 *
 *   ...body content (p-6 sm:p-8)...
 *
 *   <!-- Footer: the slot element is a right-aligned row (border-t, justify-end, gap-4) -->
 *   <div seedCardFooter><button mat-stroked-button>Cancel</button><button mat-flat-button color="primary">Save</button></div>
 * </seed-card>
 * ```
 *
 * - The header renders when there is a title or `[seedCardActions]` content.
 * - `flush` removes the body padding (the header keeps p-6), for tables and grids that run to the card edges.
 * - `flippable` (with `face`, `[cardFront]`, and `[cardBack]`) and `expanded` (with `[cardExpansion]`) are kept from Fuse.
 * - Bind the title (`[title]="t('...')"`): the host drops the native `title` attribute, so the card never shows a tooltip.
 * - `count` adds "(n)" after the title when it's above 0, e.g., the number of rows in a list card.
 */
@Component({
  selector: 'seed-card',
  templateUrl: './card.component.html',
  styleUrl: './card.component.scss',
  encapsulation: ViewEncapsulation.None,
  animations: Animations,
  changeDetection: ChangeDetectionStrategy.Eager,
  exportAs: 'card',
  imports: [MaterialImports],
  host: { '[attr.title]': 'null' },
})
export class CardComponent {
  count = input<number>()
  expanded = input(false, { transform: booleanAttribute })
  face = input<CardFace>('front')
  flippable = input(false, { transform: booleanAttribute })
  flush = input(false, { transform: booleanAttribute })
  subtitle = input<string>()
  title = input<string>()
  titleIcon = input<string>()

  @HostBinding('class') get classList(): Record<string, boolean> {
    return {
      'card-expanded': this.expanded(),
      'card-face-back': this.flippable() && this.face() === 'back',
      'card-face-front': this.flippable() && this.face() === 'front',
      'card-flippable': this.flippable(),
      'card-flush': this.flush(),
    }
  }
}
