import { ChangeDetectionStrategy, Component, computed, input, viewChild } from '@angular/core'
import type { MatMenu } from '@angular/material/menu'
import { MatMenuTrigger } from '@angular/material/menu'
import { TranslocoDirective } from '@jsverse/transloco'
import { MaterialImports } from '@seed/materials'

/**
 * The "Select Action" box that opens a page's Actions menu, the same size and look as a `seed-mat-compact` field. The page
 * sets its width, shows its label, and passes the label's ID.
 */
@Component({
  selector: 'seed-select-action',
  template: `
    <button
      class="flex h-8 w-full cursor-pointer items-center justify-between gap-2 rounded-md border border-gray-300 bg-white px-3 text-sm shadow-xs focus-visible:outline-2 focus-visible:outline-primary dark:border-gray-500 dark:bg-black/5"
      *transloco="let t"
      [attr.aria-labelledby]="labelId() + ' ' + valueId()"
      [matMenuTriggerFor]="menu()"
      type="button"
    >
      <span class="truncate text-secondary" [id]="valueId()">{{ t('Select Action') }}</span>
      <mat-icon class="icon-size-3 text-secondary" svgIcon="fa-solid:chevron-down"></mat-icon>
    </button>
  `,
  host: { class: 'block' },
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [MaterialImports, TranslocoDirective],
})
export class SelectActionComponent {
  readonly labelId = input.required<string>()
  readonly menu = input.required<MatMenu>()
  readonly valueId = computed(() => `${this.labelId()}-value`)
  private readonly _trigger = viewChild(MatMenuTrigger)

  focus(): void {
    this._trigger()?.focus()
  }
}
