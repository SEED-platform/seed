# SEED Angular Agent Guide

This guide adds Angular instructions to the [root guide](../AGENTS.md). Paths and commands below
are relative to `frontend/`.

## Project Context

Angular frontend for the SEED Platform™ (Standard Energy Efficiency Data) — an Angular app
(standalone components, no NgModules) replacing the legacy AngularJS UI. Focused on building energy
data management, with key workflows around inventory, insights/reporting, data quality, and
analyses. Paired with the Django backend in [`../backend`](../backend) of this repository.

**Stack:** Angular 22 · TypeScript 6.0 · RxJS · TailwindCSS 4 · Angular Material · Chart.js · Ag-Grid ·
Transloco (i18n) · pnpm

**Backend API (`/api/v3/` vs `/api/v4/`):** The Django backend exposes both versioned REST APIs.
The overwhelming majority of endpoints this app calls are **v3** — reuse an existing v3 endpoint
whenever one exists (the legacy AngularJS app at `../backend/seed/static/seed/` calls the same v3 endpoints
and is a good reference for request/response shape). **Do not modify v3 endpoints, and never add a
new v3 endpoint.** Only introduce or call a `/api/v4/` endpoint when a feature genuinely needs a
new backend endpoint with no v3 equivalent (see the existing v4 calls in `organization.service.ts`,
`analysis.service.ts`, `groups.service.ts`, `inventory.service.ts` for precedent) — don't default
to v4 just because it's newer.

---

## Setup & commands

Package manager is **pnpm** (a `preinstall` script fails under npm/yarn). Node 24.15+ (24.x) or
26+, pnpm >=12.

```bash
pnpm i                    # install
pnpm start                # dev server at localhost:4200 (proxies Django's paths; see proxy.conf.mjs)
pnpm watch                # build to ../backend/collected_static/ng-app, served by Django at /ng-app/
pnpm build                # production build (AoT + template typecheck)
pnpm lint                 # eslint + prettier check + stylelint, in parallel
pnpm lint:fix             # auto-fix all three
pnpm test                 # ng test (Vitest + jsdom); in an interactive terminal, watches for changes and never exits
pnpm cspell "**/*"        # spell check (also enforced per-file by eslint via @cspell/eslint-plugin)
pnpm update-translations  # pull translations from Lokalise (needs LOKALISE_TOKEN in ../.env)
```

- Dev-server proxy target is the `SEED_HOST` env var (default `http://127.0.0.1:8000`), read by
  `proxy.conf.mjs` from the environment or the repository root's `.env` (see `../.env.example`).
- Spelling: add legitimate domain-specific words to `../.spelling.dic`, not inline ignore comments.
- **Lokalise is the source of truth** for translations — `update-translations` only *pulls*, it
  never pushes new keys.
- To run the specs once and exit, as CI does (and as scripts and agents must, or the command hangs),
  use `pnpm test --watch=false`.
- To run a single spec: `pnpm test --watch=false --include='**/some.component.spec.ts'`.
- Specs use Vitest's globals (`vi.fn()`, `vi.spyOn()`, `expect`), not Jasmine. `vitest-base.config.mts`
  restores `vi.spyOn` spies and `vi.stubGlobal` stubs before each test. jsdom has no layout or
  `ResizeObserver`, so stub those where a spec needs them.
- CI (the `frontend` job in the root `.github/workflows/ci.yml`) runs `pnpm install`, `pnpm lint`,
  `pnpm test --watch=false`, and `pnpm build`.
- Tell me what keys to add to Lokalise in a simple list and I will add them and run update-translations so the public/i18n/*.json files are updated.

---

## Architecture

### Directory layout
```
src/
  @seed/           # Self-contained framework layer (derived from the Fuse admin template)
    api/           #   backend HTTP access, one folder per REST resource:
                   #   <resource>.service.ts + <resource>.types.ts (organization, property,
                   #   cycle, column, dataset, inventory, salesforce, …)
    components/    #   reusable UI kit (ag-grid, alert, card, drawer, label, modal, page, …)
    services/      #   app-wide services (config, confirmation, loading, error, media, …)
    materials/     #   MaterialImports barrel re-exporting Angular Material modules
    directives/ guards/ pipes/ routing/ validators/ styles/
  app/             # The application itself
    core/          #   auth, icons, navigation, snack-bar, transloco wiring
    layout/        #   shell layout component + layouts/
    modules/       #   lazy-loaded feature areas: inventory, insights, datasets, data-quality,
                   #   organizations, analyses, auth, profile, api, main, …
    mock-api/      #   app-specific mock API
```

### API layer (`src/@seed/api/`)
Each domain folder exports a single `@Injectable({ providedIn: 'root' })` service that follows this
pattern:
- Private `BehaviorSubject`/`ReplaySubject` holds internal state; a public `<name>$` `Observable`
  (`.asObservable()`) is exposed for consumers.
- HTTP calls use `HttpClient` with `catchError` → `ErrorService.handleError()`.

### Routing
Routing is fully lazy: each feature exports a default `Routes` array (`<feature>.routes.ts`) loaded
via `loadChildren: () => import('app/modules/<feature>/<feature>.routes')` (see `app.routes.ts`).
All authenticated routes live under the `AuthGuard`-protected block. Polymorphic paths (e.g.
inventory `properties`/`taxlots`, org `data-quality`/`derived-columns` sub-types) use custom
`UrlSegment` matcher functions instead of static path strings. Place new sibling routes **before**
dynamic `:id` routes so they aren't swallowed by the id matcher, and add a matching entry to
`src/app/core/navigation/navigation.service.ts`.

### App wiring & imports
`app.config.ts` wires Transloco, a custom `TitleStrategy` (appends "- SEED Platform™"),
`provideAuth()`, `provideIcons()`, and `provideSEED(...)`
(defined in `src/@seed/seed.provider.ts`), which registers SEED-wide providers (confirmation
dialogs, loading/media/platform/splash-screen services, HTTP interceptors) and optionally the
mock-API interceptor for local dev without a live Django backend. `tsconfig.json` defines explicit
path aliases for `@seed`, `@seed/*`, and `app/*` under `src/` without the deprecated `baseUrl`
option. Avoid deep relative (`../../..`) imports across that boundary.

### State & organization context
No NgRx/store — state lives in services via `BehaviorSubject`/`ReplaySubject` streams; components
inject services and subscribe via the `async` pipe or `takeUntil` unsubscription.
`UserService.currentOrganizationId$` is the source of truth for the active org; most API services
subscribe to it (in the constructor) to set their local `orgId`.

---

## Linting & code style

Three linters run in parallel via `pnpm lint` (or `pnpm lint:fix` to auto-fix):

| Tool | Scope | Config |
|------|-------|--------|
| ESLint + `angular-eslint` (+ `@cspell/eslint-plugin`) | `**/*.ts`, `**/*.html` | `eslint.config.mjs` |
| Prettier | `src/**/*.html` (template formatting) | `.prettierrc` |
| Stylelint | `src/**/*.{css,scss}` | `.stylelintrc.js` |

**Key ESLint rules:**
- `@typescript-eslint/consistent-type-definitions` → `type` only (never `interface`)
- `@typescript-eslint/consistent-type-imports` → always `import type` for type-only imports
- `@typescript-eslint/naming-convention` → unused variables and private members prefixed `_`
- `@typescript-eslint/member-ordering` → class order: signature → field → constructor → accessor →
  static-method → decorated-method → public-method → private-method → method
- `unused-imports/no-unused-imports` → no dead imports
- `@angular-eslint/component-selector` → element selectors, kebab-case, prefixed `seed`/`auth`/`layout`
- `@angular-eslint/template/prefer-control-flow` → use `@if`/`@for`/`@switch`, not `*ngIf`/`*ngFor`
- Spelling is enforced per-file, so a lint failure can be a spelling issue — add words to
  `../.spelling.dic`.

**Prettier (`.prettierrc`):** single quotes, no semicolons, 140-char print width, trailing commas,
2-space indent. Plugins auto-sort Tailwind classes and HTML attributes on fix.
**Stylelint:** SCSS standard. Class/id selectors must be kebab-case. Use
`rgb(var(--seed-*-rgb) / <alpha>)` for theme color tokens (the comma `rgba(var(...), a)` form is
blocked).
**EditorConfig:** 2-space indent, UTF-8, final newline, trim trailing whitespace.
**Pre-commit:** the repository's root hooks (whitespace, line endings, YAML, merge conflicts, large
files) also run on `frontend/`, in CI and in the installed git hook; check changed files with
`uv run --project ../backend pre-commit run --files <paths>`. Run `pnpm lint` before committing.
Import order/sorting and the single-quote/no-semicolon style are eslint/prettier-enforced, so run
`pnpm lint:fix` rather than hand-formatting.

---

## Key conventions

### TypeScript & Angular
- **Standalone components only** (`@Component({ imports: [...] })`), with separate `.html`/`.scss`
  files and kebab-case selectors prefixed `seed`/`auth`/`layout`.
- Angular v22 defaults to OnPush change detection. Existing components explicitly using
  `ChangeDetectionStrategy.Eager` preserve pre-v22 behavior; don't remove it without making their
  state updates compatible with OnPush.
- **Never use `any`** — use explicit types or generics. Use `type` (not `interface`) for shapes.
- Inject dependencies with `inject()` at the field level, not constructor params; prefix private
  fields with `_` (e.g. `private _cycleService = inject(CycleService)`).
- Append `$` to any observable-holding variable (e.g. `items$`).
- Consume Angular Material via the `MaterialImports` barrel from `@seed/materials`, not individual
  Material modules.
- Pass typed objects to methods rather than multiple positional parameters.
- **Prefer readability over clever code.** Favor small, single-purpose methods/getters and early
  returns over dense one-liners, deep ternary chains, or clever RxJS chaining. Move non-trivial
  logic out of templates and into the component class. (This is also why the app avoids
  `lodash`/large utility libs — see `DEVELOPER.md`.)

### RxJS
- Unsubscribe via `private readonly _unsubscribeAll$ = new Subject<void>()` +
  `takeUntil(this._unsubscribeAll$)`, calling `.next()`/`.complete()` in `ngOnDestroy()`, or use
  `AsyncPipe`. `HttpClient` observables auto-complete and don't need manual unsubscription.
- Prefer Observables over Promises throughout.

### UI consistency (read before changing how anything looks)
The same kind of element looks and behaves the same on every page. Consistency wins over a nicer
one-off.
- **Style changes are site-wide by default.** A request about one element ("make this button's icon
  gap bigger", "these scrollbars are too thick") is a request about that *kind* of element. Change
  the shared definition below so every page gets it, not the page where it was noticed. Then remove
  the local classes it makes redundant, and list the pages it affects in your summary.
- **Reuse, then extend, then create.** Look for a shared component, class, or helper first. If it's
  close, add an input or a named variant to it. Create a new shared piece only when nothing fits.
- **The second use makes it shared.** Never copy a block of markup, a class string, or a renderer to
  another page. Move it to `@seed` and use it in both places.
- **A size or look that differs is a named variant** (`seed-mat-compact`, `seed-icon-button-compact`),
  defined once beside the default. Don't resize or recolor a shared element with utilities on a page.
- **Shared logic counts too:** the delete flow, error messages, grid heights, and column icons come
  from shared code, so a fix reaches every page.
- **Special cases are fine when the purpose differs**, not just the taste (e.g. the 48px buttons on
  the auth pages). Keep one local, say why in a comment, and mention it in your summary. If a second
  page needs it, it's a variant.
- **Older pages may still break these rules.** The rules win over the nearest example, so don't copy a
  deviation. Fix it when it's in the code you're changing; otherwise report it.
- **Before finishing a shared change,** search `src/` for every use, then look at a page of each kind
  in light and dark mode.

| To change | Edit |
|-----------|------|
| Material colors, light and dark | `src/@seed/styles/themes.scss` |
| Buttons, form fields, dialogs, tabs, and other Material components | `src/@seed/styles/overrides/angular-material.scss` |
| Utilities, type scale, page gutter, scrollbars | `src/styles/tailwind.css` |
| ag-Grid details, Actions menus, snackbars | `src/styles/styles.scss` |
| Defaults: field appearance, dialog size, control colors | `src/@seed/seed.provider.ts` |
| Grid colors, borders, and striping | `gridTheme$` in `src/@seed/services/config/config.service.ts` |
| Page header, card, table card, dialog header, delete dialog | `src/@seed/components/{page,card,page/table,modal,delete-modal}/` |

### CSS & UI (TailwindCSS + Angular Material)
- Tailwind utility-first, mobile-first; **all new UI must support both light and dark themes**.
- **Where styles go:** a shared element's look belongs in the shared files above. A component's own
  layout belongs in its template or its scoped SCSS. Don't put page-specific selectors in the shared
  files.
- **Type scale:** SEED's is smaller than Tailwind's default: `text-xs` is 10px, `text-sm` 12px,
  `text-md` 13px, `text-base` 14px, and `text-lg` 16px. Every utility is `!important`, so one on a
  page overrides the shared styles.
- **Tailwind CSS v4** is configured CSS-first in `src/styles/tailwind.css` (theme, custom
  utilities, global base styles); there is no `tailwind.config.ts`. Angular compiles each stylesheet
  separately, so an SCSS file that uses `@apply`, `@variant` or `--theme()` must start with
  `@reference '#tailwind';` (after any `@use`; `#tailwind` is the `package.json` `imports` alias for
  that file). Mark important utilities with a `!` suffix (`@apply text-primary!`), not
  `@apply … !important`. In SCSS, read Tailwind colors with `--theme(--color-*)` (or `@apply`), not
  a bare `var(--color-*)`, which is only defined when a template also uses that color.
- **Colors:** never hardcode hex/rgb in templates or SCSS. Use the semantic theme utilities from
  `src/styles/tailwind.css` (`text-primary-{50-900}`, `bg-card`, `text-secondary`, …; the palettes
  live in `src/@seed/styles/user-themes.scss`), which already adapt light/dark; add a `dark:` variant
  only for a one-off the theme doesn't cover. On Material components, express intent with
  `color="primary"`/`"accent"`/`"warn"`. If you must reference a `--seed-*` variable in SCSS, use the
  `rgb(var(--seed-*-rgb) / <alpha>)` form. Surfaces and text use `bg-card`, `bg-default`,
  `bg-hover`, `text-default`, `text-secondary`, and `border`, never `bg-white`, `text-gray-900`, or
  `border-gray-*`.
- **Material theme:** component colors come from `src/@seed/styles/themes.scss`, which merges SEED's
  surface, text, and divider colors into Material's `_mat-system` map. Dark mode's primary is the
  palette's 500 (#2196f3), so Material controls need no `dark:` color fixes, and checkboxes and
  radios default to `primary` (`seed.provider.ts`), so don't set `color` on them. Restyle a Material
  component with `mat.<component>-overrides()` in `src/@seed/styles/overrides/angular-material.scss`.
  Raw `--mat-*` properties and `!important` are a last resort, only in that file, with a comment
  saying what they have to beat.
- **Separators:** `border-t` (e.g. `<div class="my-8 border-t"></div>` between sections in a card)
  or `mat-divider`, which both take the theme's colors; never `border-black`, `border-gray-*`, or hex.
- **Buttons:** every button is a 40px pill, set centrally. The only size variants are
  `seed-mat-button-large` (48px, the auth pages) and `seed-icon-button-compact` (a round 32px
  icon button for toolbars, popups, and tree rows). Pick the variant by intent rather than
  hand-styling:
  `mat-flat-button color="primary"` for the primary action, `mat-flat-button color="warn"` for a
  destructive one, `mat-stroked-button` for Cancel or a secondary action (placed before the
  primary), `mat-button` for a tertiary action, and `mat-icon-button` for icon-only. Never use
  `mat-raised-button` or a hand-rolled `bg-primary` button. Padding, height, and the 8px between an
  icon and its label are set centrally, so add no `h-*`, `size-*`, `px-*`, or `py-*`, and no
  `ml-*`/`mr-*` on the icon or label. For a page's primary (and optional
  secondary) action, don't hand-roll a button at all — pass `action`/`actionIcon`/`actionText` (and
  `action2*`) into `<seed-page [config]="...">`, which renders it consistently (see
  `organizations/cycles/cycles.component.html`).
- **Action icons:** an icon-only button for a common action (save, edit, rename, duplicate, download,
  remove, delete, new, ...) is `<seed-action-button action="edit" [label]="t('Edit cycle')"
  (pressed)="...">`, and an ag-Grid column of them is `...actionButtons(getActions)`, read in
  `cellClicked` with `clickedAction(event)` (all from `@seed/components`). They set the icon, color,
  size, tooltip, and accessible name; add a missing action to its `ACTIONS` list, not to a page.
  A group follows that list's order: what's specific to the item, save, edit, duplicate, download,
  delete, then new, in `flex items-center gap-1`. `delete` (red trash can) is only for deleting a saved
  record; taking something out of a list or form is `remove` (gray X). A text button or menu item uses
  the same icon for the same action.
- **Dates:** show every date with `formatDate()` ('Dec 31, 2026') or, when it has a time,
  `formatDateTime()` ('Dec 31, 2026, 12:56 PM'), both from `@seed/utils`. They follow the app's language.
  Don't use the `date` pipe or `toLocaleString()`. In a grid, format in `valueFormatter` and keep the raw
  value in the row, so sorting still works. Date pickers hold native `Date`s (`MatNativeDateModule` in
  `MaterialImports`), so give one an API date with `parseDate()`; a date-only string would be a day early
  in US time zones.
- **Icon sizing:** size `mat-icon` with the `icon-size-*` utility (e.g. `icon-size-4`, `icon-size-5`,
  on the spacing scale — defined in `src/styles/tailwind.css`), not raw `w-*`/`h-*` classes.
- **Spacing:** prefer flex/grid `gap-*` between sibling elements over `space-x-*`/`space-y-*` or
  manual `mr-*`/`ml-*`; use the spacing scale (any multiple of 0.25rem, e.g. `p-13`) rather than
  arbitrary-value classes like `p-[13px]`.
- **Alignment:** center an icon, label, or control on its neighbor with `flex items-center`, never
  with a nudge like `mb-2`, `-mt-1`, or `top-px`.
- **Angular Material form fields:** always the `fill` appearance (the global default in
  `seed.provider.ts`), with the label above; never `appearance="outline"` or a bare bordered
  `mat-select`. A toolbar or filter field is
  `<mat-form-field class="seed-mat-dense" subscriptSizing="dynamic">`, with a `mat-label` or an
  `aria-label` on its control. Add `seed-mat-compact` (32px, 12px text) in a toolbar above a grid,
  and use one size for the whole toolbar. A placeholder is always visible (`floatLabel: 'always'`, also a
  default there), so use it for a hint or for what an empty value means (e.g. "None"), never to repeat
  the label. Only inline table-cell selects stay bare.
- **Actions menus:** the inventory list's and the detail page's are one design, so change them
  together: a `seed-select-action` box that opens a `menu-compact` `mat-menu`, with a heading over each section, General first and the rest
  alphabetical, and one divider between sections.
- **Images/media:** prefer `webp` or `svg` formats.

### Pages, cards, dialogs, and grids
These shared pieces are the only page, card, and dialog shells; use them instead of hand-rolling
padding, borders, or headers. The look follows the Fuse admin template that `@seed` derives from.
- **Page padding:** `<seed-page padded>` wraps the content in the `page-gutter` utility (p-6,
  sm:p-10) and stacks its children with `gap-6`, including a page whose grid is only as tall as its
  rows (Analyses, Groups, Notes). The gutter is applied once: by the page, or by a layout that shares
  one header across its child routes (e.g. Columns). Pages add no `p-4`/`m-5`-style wrappers of their
  own.
- **Full-bleed pages:** a grid or map that fills the page (the inventory list, Map, Cross Cycles,
  Column Profiles, Summary, Facilities Plan) runs edge to edge, with no gutter. Each toolbar row above
  it is `page-toolbar` (12px above and below, 16px at the sides), and anything else outside the grid,
  such as a chip row or legend, lines up with it at `px-4`.
- **Page headers:** every page in a section with a left nav has a header with `sideNavToggle`, the
  button that shows or hides that nav (grid and map pages too). The nav is `<mat-drawer seedSideNav>`,
  which starts closed below the `md` breakpoint, where it opens over the page. Breadcrumbs say where
  the page is and don't repeat the title: a record's or group's start with a link back to its list,
  and a settings page's are only the section's name. On a record's pages the record's name is the title,
  its type the `subTitle`, and the page's name the last breadcrumb.
  Titles show exactly as written, so write a page's title in title case and never add `capitalize`,
  which would also change names of files and records.
- **Text links:** a link in a grid cell, table, or text is `text-primary underline dark:text-primary-400`
  (plus `cursor-pointer` when it isn't an `<a href>`), always underlined, since color alone is easy to
  miss. Breadcrumbs and the auth pages underline on hover.
- **External icon:** only a link or button that opens another site or a new tab gets the
  arrow-out-of-a-box icon (`open_in_new`, `arrow-up-right-from-square`), never one that stays in the app.
- **Page height:** `seed-page` fills the space between the header and the footer. Use that instead of
  a `calc(100vh - …)` height. For a grid or map that scrolls inside itself, add `fill`, make each
  element down to it `flex min-h-0 flex-auto flex-col`, and give the grid `min-h-60 flex-auto`, so a
  short window scrolls the page instead of squeezing out the rows. With no content `seed-page` stays as
  tall as its header, so a full-bleed grid can follow it.
- **Cards:** `seed-card` is the only boxed surface (`bg-card rounded-2xl shadow-sm`): `[title]`
  (bound, so the host shows no tooltip), `count` (shown as "(n)" only above 0; use it on every card
  that lists rows), `subtitle`, `titleIcon`, a `[seedCardActions]` header slot,
  a `[seedCardFooter]` slot (a right-aligned row: stroked Cancel, then flat Save), and `flush` to
  drop the body padding for tables and grids. Titled sections are cards stacked with `gap-6`, not
  `mat-divider`-separated blocks; see the usage comment in `card.component.ts`. A form's fields, or a
  block of filters several rows tall, go in a card; one row of filters above what it filters sits
  directly on the page. Expansion panels
  are for FAQ-style disclosure, not page sections; use `seed-expansion-flat` for one inside a card.
- **Tables:** `seed-page-table-container` is a centered, flush `seed-card` for a page's table or
  form. A `mat-table` that can grow goes in `<div class="table-scroll">`, directly inside the
  container, with a sticky header row. The card then fits a short table, and a long one scrolls
  inside the card with the page header still on screen.
- **Settings and forms:** one Save Changes in the card's footer saves the whole page, even with
  several tabs or a single toggle. A settings form's controls don't save on their own.
- **Dialogs:** the template's direct children are `<seed-modal-header>` (title, optional `subtitle`,
  `titleIcon` badge with `iconColor`, the close button, and the full-width divider under the
  header), `<mat-dialog-content>`, and exactly one `<mat-dialog-actions>`: stroked Cancel first,
  then flat primary or flat warn. Use an `<ng-container *transloco="let t">` root, not a wrapper
  `<div>`. Padding, the gray footer, and the divider are styled centrally, so add no `panelClass`,
  padding, or other divider. The default width is 40rem (max height 90vh); for another, pass a
  `MODAL_WIDTH` preset (`sm`, `md`, `lg`, `xl`, or `full`) as `width`, not px.
- **Counts in text:** pick a singular or plural key by the count ("Delete 1 Property", "Delete 3
  Properties"), never "(s)". Give text with an optional value its own key without it, so no stray
  space is left behind. This goes for titles, bodies, and buttons.
- **Confirmations and deletes:** `ConfirmationService.open()` for a simple confirm, and the shared
  `DeleteModalComponent` (`data: { model, instance, action? }`) for deletes; given `action`, it runs
  the request, shows progress and errors, and closes with `true` on success. Don't add
  feature-local delete dialogs. Inline status boxes are `<seed-alert>` in its default soft look, not
  hand-built `bg-red-50`-style boxes. A popover closes on an outside click and on Escape, which
  returns focus to its trigger.
- **ag-Grid:** `ConfigService.gridTheme$` gives every grid the theme's colors, borders, and row
  striping, and scrollbars are styled once for the whole app; don't restyle grids individually.
  Columns can't be moved (`src/app/ag-grid-modules.ts`) except in a grid that saves their order, as the
  inventory list does in the selected column list profile (`suppressMovableColumns: false`).
  Clicking a cell doesn't outline it (`styles.scss`); keyboard focus does. Don't set
  `suppressCellFocus`, which traps Tab in a grid without a pager. A dropdown cell opens its list on
  the first click (`singleClickEdit` plus `openSelectOnEdit()` from `@seed/utils`). Size a grid that
  shows all its rows with `agGridHeight(rowCount, maxHeight)` from `@seed/utils`. Mark extra data and
  derived columns with `columnNameWithIcon()` in the cell that names the column and explain them with
  `<seed-column-type-legend>` under the grid (both from `@seed/components`), which keeps the icons
  vertically centered.
- **Navigation:** the Organization group and the Settings, Columns, and record detail sidebars list
  their pages alphabetically. The overview page (Organization or Detail) comes first, above a
  divider; Settings comes last in the Organization group. A nav item stays highlighted on its child
  pages; use `regexMatch` where siblings share a prefix.

### Translations (Transloco)
Keys are the English strings themselves (identity translation — key = value in `en_US.json`); the
file is a flat `Record<string, string>` (no nesting).
- **In templates** use the structural directive (preferred):
  `<div *transloco="let t"><h2>{{ t('My Heading') }}</h2></div>`.
- **In components** import `TranslocoDirective` (not `TranslocoModule`); for programmatic strings
  (snackbars, titles) inject `TranslocoService` and call `.translate('My string')`.
- **Workflow:** new keys (key = English string, value = same string) must be registered in
  Lokalise; `pnpm update-translations` then pulls them and regenerates `public/i18n/*.json`. For
  local dev you can add a key to `public/i18n/en_US.json`, but the next pull overwrites that file,
  so report every key you added in the list described under Setup (see `docs/porting-forms.md` §9).
- Every added, changed, or removed UI string must be reflected in Lokalise's `angular` branch (the
  one `update-translations` pulls) and in `public/i18n/*.json`: report the keys to add and the keys
  your change stops using, so they can be removed.
- Every user-facing string needs a key. `pnpm lint` does **not** catch missing keys — audit
  manually and **flag** any missing ones rather than silently shipping untranslated strings. When
  asked to list strings that lack translations, print a plain list (no quotation marks or colons)
  that's easy to copy/paste. Many existing modals hardcode English strings — that's tech debt, not
  the intended pattern; new modals should use `*transloco`.

### Maps (OpenLayers)
SEED maps use **OpenLayers** (`ol`, with `ol-ext` for hex bins), which is already a dependency.
**Do not add another mapping package** (Leaflet, MapLibre, Mapbox, …). The default mapping
configuration is in `src/@seed/services/map/map.config.ts` (and `map-location.ts` for reading a
record's geometry); import it instead of retyping literals, and change a default there.

| Setting | Default |
|---------|---------|
| Library | `ol` (OpenLayers); no `ol.css`, so a map draws its own controls |
| Data projection | `MAP_DATA_PROJECTION` = `EPSG:4326` (lon/lat). The API's WKT is `SRID=4326;…`, so strip the prefix with `stripSrid` |
| View projection | `MAP_VIEW_PROJECTION` = `EPSG:3857`. Read features with `dataProjection` and `featureProjection`, and place a point with `fromLonLat` |
| Base maps | `BASE_MAPS`: **Map** (OpenStreetMap, `ol/source/OSM`) and **Satellite** (Esri World Imagery, `SATELLITE_TILE_URL` on `ol/source/XYZ`), made by `createBaseMapLayers()`. The user's choice is `MapService.baseMap`, kept while the app is open |
| Default view | `MAP_DEFAULT_CENTER` = [-99.066067, 39.390897] (the middle of the US), `MAP_DEFAULT_ZOOM` = 4.5 |
| Zoom | `MAP_LOCATION_ZOOM` = 17 for one place (about a city block), at most `MAP_MAX_ZOOM` = 19 (the imagery's limit); an outline is fitted to at most 18 |
| Location | `geometryLocation` gives [lon, lat] from `long_lat`, else `latitude` and `longitude`; `hasMapGeometry` says whether a record has anything to show |
| Attribution | Each base map's `attribution` is shown on the map; the About page credits both |
| Controls | The component's own buttons: base map, zoom in and out, reset. In a small map embedded in a page that scrolls, the wheel zooms only with Ctrl or Command, so it does not capture the page's scrolling |

- **Tile hosts and CSP:** tiles load from `tile.openstreetmap.org` and `server.arcgisonline.com`,
  which must be in the `img-src` of `../docker/nginx/seed-csp.conf`. Add a host there when a map
  adds a tile source (see `../docker/AGENTS.md`).
- **Reference implementation:** the property and tax lot detail map,
  `src/app/modules/inventory-detail/detail/map.component.ts`, shown in the page header through
  `seed-page`'s `seedPageHeaderControls` slot.
- **Accessibility:** give a map a labelled region and a focusable target, and keep every control a
  real button with a label, so a map is never the only way to reach what the page says.

### Empty & loading states
- An empty list, grid, or page shows `<seed-not-found>`, a full-width card with the message and,
  inside the element, an optional hint or button. On a full-bleed page add `class="page-gutter"`.
- A page's own progress is `<seed-progress-bar [outline]="true">`, which puts it in a card. Don't
  position either one with `absolute` over the page; over a chart, center it in the chart's own box.
- When no program is selected/available, show only the "No Programs Found" empty state — do **not**
  render chart containers, chart grids, table sections, or loading spinners.
- Show loading indicators only when a valid program is present and a fetch is in progress.

### Accessibility
- Follow Section 508 rules; flag any accessibility concerns in your response.

---

## Change discipline
- Make minimal, targeted edits — don't reformat unrelated code or templates. For a style change, the
  targeted edit is the shared definition plus the overrides it replaces (see "UI consistency"), even
  when that touches several pages.
- Preserve existing component `@Input()`/`@Output()` contracts and routing behavior.
- Don't add dependencies without a clear need.
- Don't change API payload shapes without explicit approval.
- Don't delete or edit the legacy AngularJS code (`../backend/seed/static/seed/`) as part
  of a migration PR unless explicitly asked — it keeps serving `/app/` until the team retires it.

## Definition of done

```bash
pnpm lint                                         # eslint + prettier + stylelint (use pnpm lint:fix to auto-fix)
pnpm test --watch=false                           # Vitest, once, as CI runs it
pnpm build                                         # AoT build + template typecheck
```

All three must pass for the files you touched. When the developer says the change looks good (or
is ready to commit), run the same checks CI runs before handing off, so nothing fails once pushed:
the three commands above plus the root pre-commit hooks on every changed file
(`uv run --project ../backend pre-commit run --files <paths>`, including new untracked files), and
for backend changes the quality checks in the [root guide](../AGENTS.md). Report any failures
rather than calling the work done.

For anything interactive or backend-driven (a new page,
form, grid, drag-and-drop, filter, etc.) that isn't a pure refactor/style change, these checks are
necessary but **not sufficient** — lint and build don't run the code and the unit tests don't hit a real backend, so none of them catches a missing ag-grid
module registration, a wrong assumption about an API response's field names/shape, a route-param
reactivity bug, or a layout that only breaks with real data. Actually load the page against a live
backend with real seeded data and click through it with the Playwright MCP tools before calling the
work done — see [`docs/local-testing.md`](docs/local-testing.md) for standing up a throwaway
backend + seed data in this environment (including gotchas already discovered). Publish a couple of
`browser_take_screenshot` captures (the overall page, plus the notable new interaction) to the PR
description.

Then summarize: what changed, why, files touched, validation run, and remaining risks. Keep PR
messages brief — a one-line title plus an itemized list of changes (no lengthy prose).

---

## Migrating legacy pages & forms

This app is actively replacing the legacy AngularJS 1.x frontend (`../backend/seed/static/seed/`),
often by several agents in parallel. Don't re-derive conventions from scratch each
time — follow the docs below and copy the canonical examples they reference:

- **[`docs/porting-forms.md`](docs/porting-forms.md)** — the form-specific recipe: canonical
  full-page/modal form components to copy, the reusable service integration points (`CycleService`,
  `ColumnService`, `SnackBarService`, `ErrorService`, …), the validation/confirm/save flow, and the
  Transloco + Lokalise workflow. It also covers non-form interactive workspaces (e.g. the dual-grid
  drag-and-drop `datasets/pairing` page), so check its examples table for the closest match before
  assuming a `FormGroup`/save-flow shape.
- **[`docs/local-testing.md`](docs/local-testing.md)** — how to actually run and click through
  what you built (throwaway backend + seeded data + the Playwright MCP tools). Required before
  calling a migration done — see "Definition of done" above.

Don't reimplement backend logic — the API usually already exists in `SEED-platform/seed`. When a
legacy page's own settings/config mechanism (e.g. a bespoke `localStorage`-backed column picker)
duplicates something this app already provides (e.g. the List View Profile selector), reuse the
existing mechanism.

**Intentionally not implementing:**
- **Inventory Plots** (`/{type}/plots`) — was unlinked and effectively unused in the old UI (a
  fixed 2×2 grid of hardcoded scatter plots); superseded by the Insights module.
- **Sub-organization management** (`/accounts/:org/sub_org`) — the project is moving toward access
  levels instead of sub-orgs.
- **Pairing settings** (`/data/pairing/:importfile_id/{type}/settings`) — the ported pairing
  workflow reuses the existing List View Profile column selector instead of a second, parallel
  column-config page.
