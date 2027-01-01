import { ChangeDetectionStrategy, Component, computed, input, output } from '@angular/core'
import { MaterialImports } from '@seed/materials'

const COLORS = {
  green: 'fill-green-700 dark:fill-green-500',
  cyan: 'fill-cyan-600 dark:fill-cyan-400',
  neutral: 'text-secondary',
  primary: 'fill-primary-700 dark:fill-primary-400',
  red: 'fill-red-700 dark:fill-red-400',
}

/**
 * How each action looks, in the order that a group of them is shown: what's specific to the item first, `delete` last,
 * then `new`, which doesn't act on the item
 */
const ACTIONS = {
  apply: { icon: 'fa-solid:check', color: COLORS.primary },
  start: { icon: 'fa-solid:play', color: COLORS.primary },
  stop: { icon: 'fa-solid:stop', color: COLORS.red },
  chart: { icon: 'fa-solid:chart-column', color: COLORS.primary },
  upload: { icon: 'fa-solid:cloud-arrow-up', color: COLORS.primary },
  /** Adds something to the item, e.g., a service to a system */
  addTo: { icon: 'fa-solid:plus', color: COLORS.primary },
  refresh: { icon: 'fa-solid:arrows-rotate', color: COLORS.neutral },
  undo: { icon: 'fa-solid:rotate-left', color: COLORS.neutral },
  save: { icon: 'fa-solid:floppy-disk', color: COLORS.green },
  edit: { icon: 'fa-solid:pencil', color: COLORS.cyan },
  rename: { icon: 'fa-solid:pencil', color: COLORS.cyan },
  /** Only for a list that has both, so they differ */
  renameBesideEdit: { icon: 'fa-solid:i-cursor', color: COLORS.cyan },
  duplicate: { icon: 'fa-solid:copy', color: COLORS.cyan },
  download: { icon: 'fa-solid:cloud-arrow-down', color: COLORS.neutral },
  /** Takes the item out of a list or form, without deleting a saved record */
  remove: { icon: 'fa-solid:xmark', color: COLORS.neutral },
  delete: { icon: 'fa-solid:trash', color: COLORS.red },
  new: { icon: 'fa-solid:plus', color: COLORS.primary },
} as const

export type ActionType = keyof typeof ACTIONS

export const ACTION_ORDER = Object.keys(ACTIONS) as ActionType[]

/** An icon button for a common action, so each has the same icon and color everywhere. Its label is also its tooltip. */
@Component({
  selector: 'seed-action-button',
  template: `
    <button
      [class.seed-icon-button-compact]="compact()"
      [attr.aria-label]="label()"
      [attr.data-action]="action()"
      [disabled]="disabled()"
      [matTooltip]="label()"
      (click)="pressed.emit($event)"
      mat-icon-button
      type="button"
    >
      <mat-icon class="icon-size-4.5" [class]="look().color" [svgIcon]="look().icon"></mat-icon>
    </button>
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: { class: 'inline-flex shrink-0' },
  imports: [MaterialImports],
})
export class ActionButtonComponent {
  readonly action = input.required<ActionType>()
  /** Translated, e.g., 'Edit cycle' */
  readonly label = input.required<string>()
  /** 32px instead of 40px, for toolbars with compact fields, popups, and grid rows */
  readonly compact = input(false)
  readonly disabled = input(false)
  readonly pressed = output<MouseEvent>()

  protected readonly look = computed(() => ACTIONS[this.action()])
}
