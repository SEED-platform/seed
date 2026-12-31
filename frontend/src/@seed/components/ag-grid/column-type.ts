import { ChangeDetectionStrategy, Component, input } from '@angular/core'
import { TranslocoDirective } from '@jsverse/transloco'

/*
 * Grids mark extra data and derived columns with an icon after the column's name, explained by a legend under the grid.
 * Both lay the icon out in a flex row, so it's centered on the text whatever its size.
 */

export type ColumnType = 'derived' | 'extraData'

const COLUMN_TYPE_ICONS: Record<ColumnType, { name: string; size: string }> = {
  derived: { name: 'link', size: 'text-sm' },
  // This glyph fills more of its box, so it's a size smaller to look the same
  extraData: { name: 'emergency', size: 'text-xs' },
}

/**
 * A grid cell's column name followed by the icon for its type, which screen readers announce by the given label
 * (e.g. the translated 'Derived Column')
 */
export const columnNameWithIcon = (name: string, type: ColumnType, label: string): HTMLElement => {
  const { name: iconName, size } = COLUMN_TYPE_ICONS[type]
  const container = document.createElement('span')
  container.className = 'inline-flex items-center gap-1'
  container.append(document.createTextNode(name))

  const icon = document.createElement('span')
  icon.className = `material-icons leading-none text-secondary ${size}`
  icon.textContent = iconName
  icon.setAttribute('role', 'img')
  icon.setAttribute('aria-label', label)
  container.append(icon)

  return container
}

/** The legend under a grid that marks column types, with room for more items after them */
@Component({
  selector: 'seed-column-type-legend',
  template: `
    <div class="flex flex-wrap items-center gap-4 text-sm text-secondary italic" *transloco="let t">
      @if (extraData()) {
        <span class="flex items-center gap-1">
          <span class="material-icons text-base leading-none" aria-hidden="true">emergency</span>{{ t('Extra Data Column') }}
        </span>
      }
      @if (derived()) {
        <span class="flex items-center gap-1">
          <span class="material-icons text-base leading-none" aria-hidden="true">link</span>{{ t('Derived Column') }}
        </span>
      }
      <ng-content></ng-content>
    </div>
  `,
  host: { class: 'block' },
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [TranslocoDirective],
})
export class ColumnTypeLegendComponent {
  readonly extraData = input(true)
  readonly derived = input(true)
}
