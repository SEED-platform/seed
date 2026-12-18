import type { ModuleWithProviders } from '@angular/core'
import { provideTranslocoMissingHandler, TranslocoTestingModule } from '@jsverse/transloco'
import { InterpolatingMissingHandler } from './transloco-missing-handler'

export function getTranslocoTestingModule(translations: Record<string, string> = {}): ModuleWithProviders<TranslocoTestingModule> {
  const testing = TranslocoTestingModule.forRoot({
    langs: { en_US: translations },
    translocoConfig: { availableLangs: ['en_US'], defaultLang: 'en_US' },
    preloadLangs: true,
  })
  return { ...testing, providers: [...(testing.providers ?? []), provideTranslocoMissingHandler(InterpolatingMissingHandler)] }
}
