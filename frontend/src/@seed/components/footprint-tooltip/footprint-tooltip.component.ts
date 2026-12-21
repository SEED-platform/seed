import { ChangeDetectionStrategy, Component, signal } from '@angular/core'
import type { ITooltipParams } from 'ag-grid-community'
import type { FootprintShape } from './footprint'

// A cell's tooltip params, with the name of what the footprint is of when the column's heading isn't it (e.g., in the
// property detail's grid, where the heading is that of the record and the row's field is the footprint's name)
export type FootprintTooltipParams = ITooltipParams<unknown, string> & { label?: string }

/*
 * The tooltip of a footprint cell: a picture of the footprint's shape, as the legacy inventory list shows. OpenLayers reads
 * the footprint, so it is loaded when the first one is hovered, rather than with the list or the detail. A footprint that
 * can't be drawn is shown as its text.
 */
@Component({
  selector: 'seed-footprint-tooltip',
  template: `
    @if (shape(); as shape) {
      <div class="p-2">
        <svg
          [attr.aria-label]="label"
          [attr.viewBox]="'0 0 ' + shape.width + ' ' + shape.height"
          [style.height.px]="shape.height"
          [style.width.px]="shape.width"
          role="img"
        >
          <path class="fill-orange-300 stroke-gray-400" [attr.d]="shape.path" fill-rule="evenodd" stroke-width="1" />
        </svg>
      </div>
    } @else if (shape() === null) {
      <p class="max-w-xs p-2 text-sm break-all">{{ text }}</p>
    }
  `,
  changeDetection: ChangeDetectionStrategy.Eager,
  // The inventory grid stretches what Angular inserts to the width of its container (see styles.scss), which would stretch
  // the tooltip, so the width is set inline
  host: { class: 'block rounded border bg-card shadow-lg', style: 'width: fit-content' },
})
export class FootprintTooltipComponent {
  // Undefined until the footprint is read, and null when it can't be drawn
  readonly shape = signal<FootprintShape | null | undefined>(undefined)
  label = ''
  text = ''

  agInit(params: FootprintTooltipParams): void {
    this.text = params.value ?? ''
    // The column's heading names what the picture is of
    this.label = params.label ?? params.colDef?.headerName ?? ''
    void import('./footprint').then(({ footprintShape }) => {
      this.shape.set(footprintShape(this.text))
    })
  }
}
