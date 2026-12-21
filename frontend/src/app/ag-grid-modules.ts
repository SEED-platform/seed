import { AllCommunityModule, enableDevValidations, ModuleRegistry } from 'ag-grid-community'

declare const ngDevMode: boolean | undefined

ModuleRegistry.registerModules([AllCommunityModule])

// Logs AG Grid's full warnings rather than error codes. Production builds drop this, unlike with `isDevMode()`.
if (typeof ngDevMode === 'undefined' || ngDevMode) enableDevValidations({ showOverlayOn: ['error'] })
