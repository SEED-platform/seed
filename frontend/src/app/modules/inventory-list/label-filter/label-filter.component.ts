import { OverlayModule, STANDARD_DROPDOWN_BELOW_POSITIONS } from '@angular/cdk/overlay'
import type { ElementRef } from '@angular/core'
import { Component, computed, effect, input, output, signal, viewChild } from '@angular/core'
import { TranslocoDirective } from '@jsverse/transloco'
import type { Label, LabelOperator, LabelSelections } from '@seed/api'
import { labelColor } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import { hasLabelSelections, isLabelSelected, toggleLabel } from './label-selections'

/*
 * A button that opens a panel for choosing labels to filter by: those that records must have (AND), must have at least
 * one of (OR), or can't have (Exclude)
 */
@Component({
  selector: 'seed-label-filter',
  templateUrl: './label-filter.component.html',
  imports: [MaterialImports, OverlayModule, TranslocoDirective],
})
export class LabelFilterComponent {
  private readonly _toggleButton = viewChild.required<ElementRef<HTMLButtonElement>>('toggleButton')
  private readonly _searchInput = viewChild<ElementRef<HTMLInputElement>>('searchInput')

  readonly labels = input<Label[]>([])
  readonly selections = input.required<LabelSelections>()
  readonly selectionsChange = output<LabelSelections>()

  readonly operators: { operator: LabelOperator; heading: string; ariaLabel: string }[] = [
    { operator: 'and', heading: 'AND', ariaLabel: '{{label}} AND' },
    { operator: 'or', heading: 'OR', ariaLabel: '{{label}} OR' },
    { operator: 'exclude', heading: 'Exclude', ariaLabel: '{{label}} Exclude' },
  ]
  readonly labelColor = labelColor
  readonly positions = STANDARD_DROPDOWN_BELOW_POSITIONS
  readonly opened = signal(false)
  readonly search = signal('')
  // Labels whose names the panel cuts short, which show their full names on hover
  readonly truncatedLabelIds = signal(new Set<number>())

  readonly hasSelections = computed(() => hasLabelSelections(this.selections()))
  readonly filteredLabels = computed(() => {
    const search = this.search().trim().toLowerCase()
    return this.labels().filter(({ name }) => name.toLowerCase().includes(search))
  })

  constructor() {
    // The panel opens ready to type in
    effect(() => {
      this._searchInput()?.nativeElement.focus()
    })
  }

  isSelected(labelId: number, operator: LabelOperator): boolean {
    return isLabelSelected(this.selections(), labelId, operator)
  }

  toggle(labelId: number, operator: LabelOperator): void {
    this.selectionsChange.emit(toggleLabel(this.selections(), labelId, operator))
  }

  // The button closes the panel itself
  onOutsideClick(event: MouseEvent): void {
    if (!this._toggleButton().nativeElement.contains(event.target as Node)) this.close()
  }

  // Escape, which detaches the panel, returns focus to the button, so keyboard users stay in place
  close(refocus = false): void {
    if (!this.opened()) return
    this.opened.set(false)
    this.search.set('')
    if (refocus) this._toggleButton().nativeElement.focus()
  }

  // Measured when the pointer enters the list, so a name's tooltip is enabled before the pointer reaches it
  findTruncatedLabels(list: HTMLElement): void {
    const names = [...list.querySelectorAll<HTMLElement>('[data-label-id]')]
    this.truncatedLabelIds.set(new Set(names.filter((name) => name.scrollWidth > name.clientWidth).map((name) => Number(name.dataset.labelId))))
  }
}
