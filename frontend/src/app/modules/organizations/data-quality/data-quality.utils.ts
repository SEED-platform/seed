import type { DateAdapter } from '@angular/material/core'
import type { TranslocoService } from '@jsverse/transloco'
import type { Rule, UnitSymbols } from '@seed/api'
import { formatDate } from '@seed/utils'

export class DataQualityUtils {
  private static _unitLookup = {
    'ft**2': 'ft²',
    'm**2': 'm²',
    'kBtu/ft**2/year': 'kBtu/ft²/yr',
    'gal/ft**2/year': 'gal/ft²/yr',
    'GJ/m**2/year': 'GJ/m²/yr',
    'MJ/m**2/year': 'MJ/m²/yr',
    'kWh/m**2/year': 'kWh/m²/yr',
    'kBtu/m**2/year': 'kBtu/m²/yr',
  }

  static getDisplayName(columnDisplayName: string, rule: Rule, transloco: TranslocoService): string {
    return `${columnDisplayName} ${this.getCriteria(rule, transloco)}`
  }

  static getCriteria(rule: Rule, transloco: TranslocoService): string {
    switch (rule.condition) {
      case 'not_null':
        return transloco.translate('if null')
      case 'required':
        return transloco.translate('if missing')
      case 'include':
        return transloco.translate('if it contains "{{text}}"', { text: rule.text_match })
      case 'exclude':
        return transloco.translate('if it does not contain "{{text}}"', { text: rule.text_match })
      case 'range':
        return this.getRangeText(rule, transloco)
      default:
        return rule.condition
    }
  }

  /*
   * builds a readable, translated string for the range criteria
   * ex: "if greater than [ 100 ] ft²"
   * ex: "if % change across cycles is less than [ 100 ] ft²"
   */
  static getRangeText(rule: Rule, transloco: TranslocoService): string {
    const { cross_cycle, min, max, data_type, severity, units } = rule
    const unitText = this._unitLookup[units as UnitSymbols] || ''
    const valid = severity === 2

    if (min !== null && max !== null) {
      const params = {
        min: this._formatBound(min, data_type),
        max: this._formatBound(max, data_type),
        units: unitText,
      }
      if (cross_cycle) {
        return valid
          ? transloco.translate('if % change across cycles is inside [ {{min}} ] and [ {{max}} ] {{units}}', params)
          : transloco.translate('if % change across cycles is outside [ {{min}} ] and [ {{max}} ] {{units}}', params)
      }
      return valid
        ? transloco.translate('if inside [ {{min}} ] and [ {{max}} ] {{units}}', params)
        : transloco.translate('if outside [ {{min}} ] and [ {{max}} ] {{units}}', params)
    }

    if (min === null && max === null) return ''

    // A lone min reads "greater than" for a Valid rule and "less than" otherwise; a lone max is the reverse
    const greater = min !== null ? valid : !valid
    const params = { value: this._formatBound(min ?? max, data_type), units: unitText }
    if (cross_cycle) {
      return greater
        ? transloco.translate('if % change across cycles is greater than [ {{value}} ] {{units}}', params)
        : transloco.translate('if % change across cycles is less than [ {{value}} ] {{units}}', params)
    }
    return greater
      ? transloco.translate('if greater than [ {{value}} ] {{units}}', params)
      : transloco.translate('if less than [ {{value}} ] {{units}}', params)
  }

  /** Rules store dates as numbers, e.g., 20261231 */
  static formatDate(dateYMD: number): string {
    return formatDate(dateYMD.toString().replace(/^(\d{4})(\d{2})(\d{2})$/, '$1-$2-$3'))
  }

  static toDate(dateYMD: number | null, adapter: DateAdapter<Date>): Date | null {
    if (!dateYMD) return null
    return adapter.createDate(Math.floor(dateYMD / 10_000), (Math.floor(dateYMD / 100) % 100) - 1, dateYMD % 100)
  }

  static fromDate(date: Date | null, adapter: DateAdapter<Date>): number | null {
    return date ? adapter.getYear(date) * 10_000 + (adapter.getMonth(date) + 1) * 100 + adapter.getDate(date) : null
  }

  private static _formatBound(value: number, data_type: Rule['data_type']): string {
    if (data_type === 2) return this.formatDate(value)
    // Years have no thousands separator
    return data_type === 3 ? String(value) : value.toLocaleString()
  }
}
