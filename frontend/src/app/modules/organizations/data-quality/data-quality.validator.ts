import { inject, Injectable } from '@angular/core'
import { type ValidatorFn } from '@angular/forms'
import { TranslocoService } from '@jsverse/transloco'
import type { DataQualityFormGroup, Rule } from '@seed/api'
import { DATATYPE_LOOKUP } from './constants'

// Translated messages shown under the rule form
type RuleErrors = Partial<Record<'dataTypeMismatch' | 'invalidLabel' | 'rangeMismatch' | 'rangeRequired' | 'textMatchRequired', string>>

@Injectable({ providedIn: 'root' })
export class DataQualityValidator {
  private _transloco = inject(TranslocoService)

  hasRange(): ValidatorFn {
    return (formGroup: DataQualityFormGroup): RuleErrors | null => {
      const { min, max, condition, data_type } = formGroup.value

      if (condition !== 'range') return null
      if (min === null && max === null) return { rangeRequired: this._transloco.translate('Min or max required') }
      // cant have a mismatch if one is null
      if (min === null || max === null) return null

      // date check
      if (data_type === 2) {
        const minDate = new Date(min)
        const maxDate = new Date(max)
        return minDate >= maxDate ? { rangeMismatch: this._transloco.translate('Min must be before max') } : null
      }

      if (min >= max) return { rangeMismatch: this._transloco.translate('Min must be before max') }

      return null
    }
  }

  hasTextMatch(): ValidatorFn {
    return (formGroup: DataQualityFormGroup): RuleErrors | null => {
      const { condition, text_match } = formGroup.value

      if (['exclude', 'include'].includes(condition) && !text_match) {
        return { textMatchRequired: this._transloco.translate('Text match required') }
      }

      return null
    }
  }

  dataTypeMatch(currentRules: Rule[]): ValidatorFn {
    return (formGroup: DataQualityFormGroup): RuleErrors | null => {
      const { id, field, data_type } = formGroup.value
      const fieldRules = currentRules.filter((rule) => rule.field === field && rule.id !== id)
      if (!fieldRules.length) return null

      const existingDataType = DATATYPE_LOOKUP[fieldRules[0].data_type]
      if (!existingDataType) return null
      if (data_type !== fieldRules[0].data_type) {
        const dataType = this._transloco.translate(existingDataType)
        return {
          dataTypeMismatch: this._transloco.translate('Rules of the same field cannot have different data types. Try [ {{dataType}} ]', {
            dataType,
          }),
        }
      }

      return null
    }
  }

  hasValidLabel(): ValidatorFn {
    return (formGroup: DataQualityFormGroup): RuleErrors | null => {
      const { severity, status_label } = formGroup.value

      if (severity === 2 && !status_label) return { invalidLabel: this._transloco.translate('Valid severity must have a label') }

      return null
    }
  }
}
