/**
 * Dialog width presets. Pass one as `width` to `MatDialog.open()`; MAT_DIALOG_DEFAULT_OPTIONS already applies `md`
 * and caps every dialog at 80vw.
 */
export const MODAL_WIDTH = {
  sm: '28rem',
  md: '40rem',
  lg: '50rem',
  xl: '60rem',
  full: '80rem',
} as const

/** Colors of the icon badge in seed-modal-header, the same set as the confirmation dialog's icon colors */
export type ModalIconColor = 'primary' | 'accent' | 'warn' | 'basic' | 'info' | 'success' | 'warning' | 'error'
