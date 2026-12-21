import { inject, Injectable } from '@angular/core'
import type { TranslocoMissingHandlerData } from '@jsverse/transloco'
import { DefaultMissingHandler, TRANSLOCO_TRANSPILER } from '@jsverse/transloco'

/**
 * Transloco returns the key as it is when a language has no translation for it, which leaves any `{{param}}` in
 * the key showing on screen. Fill the params into the key instead, so a key that is not in a catalog yet (or not
 * in the active language's catalog) still reads as the English sentence.
 */
@Injectable()
export class InterpolatingMissingHandler extends DefaultMissingHandler {
  private _transpiler = inject(TRANSLOCO_TRANSPILER)

  override handle(key: string, config: TranslocoMissingHandlerData, params?: Record<string, unknown>): string {
    const missing = super.handle(key, config)
    if (!params || !Object.keys(params).length) return missing
    return String(this._transpiler.transpile({ value: missing, params, translation: {}, key }))
  }
}
