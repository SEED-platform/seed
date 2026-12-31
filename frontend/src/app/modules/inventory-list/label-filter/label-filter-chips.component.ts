import type { ElementRef } from '@angular/core'
import { afterNextRender, Component, computed, inject, Injector, input, output, viewChildren } from '@angular/core'
import { TranslocoDirective } from '@jsverse/transloco'
import type { Label, LabelOperator, LabelSelections } from '@seed/api'
import { MaterialImports } from '@seed/materials'

export type LabelChip = {
  id: number;
  name: string;
  operator: LabelOperator;
  prefix: string;
}

/*
 * Renders one blue badge per label filter, each with an X button that emits `removed`.
 * The host uses `display: contents` so the badges flow inside the parent's flex/gap layout.
 */
@Component({
  selector: 'seed-label-filter-chips',
  templateUrl: './label-filter-chips.component.html',
  host: { class: 'contents' },
  imports: [MaterialImports, TranslocoDirective],
})
export class LabelFilterChipsComponent {
  private _injector = inject(Injector)
  private readonly _removeButtons = viewChildren<ElementRef<HTMLButtonElement>>('removeButton')

  readonly labels = input<Label[]>([])
  readonly selections = input.required<LabelSelections>()
  readonly removed = output<LabelChip>()

  readonly chips = computed<LabelChip[]>(() => {
    const names = new Map(this.labels().map(({ id, name }) => [id, name]))
    const { andLabels, orLabels, excludeLabels } = this.selections()
    const chipsFor = (ids: number[], operator: LabelOperator, prefix: string) =>
      ids.map((id) => ({ id, name: names.get(id) ?? `${id}`, operator, prefix }))
    return [...chipsFor(andLabels, 'and', 'AND'), ...chipsFor(orLabels, 'or', 'OR'), ...chipsFor(excludeLabels, 'exclude', 'Exclude')]
  })

  // Focus moves to the next badge (or the last one), so keyboard users stay in place
  remove(chip: LabelChip, index: number): void {
    this.removed.emit(chip)
    const focusBadge = () => {
      const buttons = this._removeButtons()
      buttons[Math.min(index, buttons.length - 1)]?.nativeElement.focus()
    }
    afterNextRender(focusBadge, { injector: this._injector })
  }
}
