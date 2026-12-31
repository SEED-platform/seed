import { AllCommunityModule, enableDevValidations, ModuleRegistry, provideGlobalGridOptions } from 'ag-grid-community'

declare const ngDevMode: boolean | undefined

ModuleRegistry.registerModules([AllCommunityModule])

// Columns can only be moved in a grid that saves their order, which sets this to `false` (e.g., the inventory list).
provideGlobalGridOptions({ suppressMovableColumns: true })

// Logs AG Grid's full warnings rather than error codes. Production builds drop this, unlike with `isDevMode()`.
if (typeof ngDevMode === 'undefined' || ngDevMode) enableDevValidations({ showOverlayOn: ['error'] })
