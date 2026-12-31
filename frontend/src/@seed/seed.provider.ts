import { provideHttpClient, withInterceptors, withXhr } from '@angular/common/http'
import type { EnvironmentProviders, Provider } from '@angular/core'
import { importProvidersFrom, inject, provideAppInitializer, provideEnvironmentInitializer } from '@angular/core'
import type { MatCheckboxDefaultOptions } from '@angular/material/checkbox'
import { MAT_CHECKBOX_DEFAULT_OPTIONS } from '@angular/material/checkbox'
import type { MatDialogConfig } from '@angular/material/dialog'
import { MAT_DIALOG_DEFAULT_OPTIONS, MatDialogModule } from '@angular/material/dialog'
import { MAT_FORM_FIELD_DEFAULT_OPTIONS } from '@angular/material/form-field'
import type { MatRadioDefaultOptions } from '@angular/material/radio'
import { MAT_RADIO_DEFAULT_OPTIONS } from '@angular/material/radio'
import type { MatSlideToggleDefaultOptions } from '@angular/material/slide-toggle'
import { MAT_SLIDE_TOGGLE_DEFAULT_OPTIONS } from '@angular/material/slide-toggle'
import { MOCK_API_DEFAULT_DELAY, mockApiInterceptor } from '@seed/mock-api'
import type { SEEDConfig } from '@seed/services'
import {
  ConfirmationService,
  loadingInterceptor,
  LoadingService,
  MediaWatcherService,
  PlatformService,
  SEED_CONFIG,
  SplashScreenService,
} from '@seed/services'
import { MockApiService } from '../app/mock-api'

export type SEEDProviderConfig = {
  mockApi?: {
    enabled: boolean;
    delay?: number;
  };
  seed?: SEEDConfig;
}

/**
 * SEED provider
 */
export const provideSEED = (config: SEEDProviderConfig): (Provider | EnvironmentProviders)[] => {
  // Base providers
  const providers: (Provider | EnvironmentProviders)[] = [
    {
      // Use the 'fill' appearance on Angular Material form fields by default. The label is always drawn above the field,
      // so float it always too: otherwise Material hides an empty field's placeholder until it has focus
      provide: MAT_FORM_FIELD_DEFAULT_OPTIONS,
      useValue: {
        appearance: 'fill',
        floatLabel: 'always',
      },
    },
    {
      // Checkboxes and radio buttons default to the accent color (slate), which is invisible on dark cards
      provide: MAT_CHECKBOX_DEFAULT_OPTIONS,
      useValue: { color: 'primary', clickAction: 'check-indeterminate' } satisfies MatCheckboxDefaultOptions,
    },
    {
      provide: MAT_RADIO_DEFAULT_OPTIONS,
      useValue: { color: 'primary' } satisfies MatRadioDefaultOptions,
    },
    {
      // Slide toggles also default to accent, which leaves the checked track barely distinguishable from the off track; Fuse uses primary
      provide: MAT_SLIDE_TOGGLE_DEFAULT_OPTIONS,
      useValue: { color: 'primary' } satisfies MatSlideToggleDefaultOptions,
    },
    {
      // Default dialog size; a panelClass default would be replaced by callers' panel classes, so there is none
      provide: MAT_DIALOG_DEFAULT_OPTIONS,
      useValue: { width: '40rem', maxHeight: '90vh', maxWidth: '80vw' } satisfies MatDialogConfig,
    },
    {
      provide: MOCK_API_DEFAULT_DELAY,
      useValue: config.mockApi?.delay ?? 0,
    },
    {
      provide: SEED_CONFIG,
      useValue: config.seed ?? {},
    },

    importProvidersFrom(MatDialogModule),
    provideEnvironmentInitializer(() => inject(ConfirmationService)),

    provideHttpClient(withXhr(), withInterceptors([loadingInterceptor])),
    provideEnvironmentInitializer(() => inject(LoadingService)),
    provideEnvironmentInitializer(() => inject(MediaWatcherService)),
    provideEnvironmentInitializer(() => inject(PlatformService)),
    provideEnvironmentInitializer(() => inject(SplashScreenService)),
  ]

  // Mock Api services
  if (config.mockApi?.enabled) {
    providers.push(
      provideHttpClient(withXhr(), withInterceptors([mockApiInterceptor])),
      provideAppInitializer(() => {
        inject(MockApiService)
      }),
    )
  }

  // Return the providers
  return providers
}
