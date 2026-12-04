# Legacy AngularJS Agent Guide

This guide adds legacy frontend instructions to the
[root guide](../../../../AGENTS.md) and [backend guide](../../../AGENTS.md).
Paths and commands below are relative to `backend/`.
It covers the assets under this directory; the root guide also directs template
and landing-page work here as a shared reference.

## Entry Points

- The legacy app serves `/app/`. Routes and modules live in
  `seed/static/seed/js/seed.js`; behavior lives in `js/controllers/` and
  `js/services/` beneath `seed/static/seed/`, and views live in `partials/`.
- Django script loading lives in `seed/templates/seed/_scripts.html`.
  Keep AngularJS injection arrays aligned with function parameters when adding
  or removing services.
- The new Angular app lives in `frontend/` at the repository root, not in this
  directory. Follow the root guide's migration boundaries when working across the two UIs.

## Translations

- The `translate` directive and filter look up keys in
  `seed/static/seed/locales/{en_US,es,fr_CA}.json`. Add new keys there, and to
  Lokalise's `angular` branch (not `master`), as described in the root guide's
  [Translations (Lokalise)](../../../../AGENTS.md#translations-lokalise) section.
- `script/get_angular_translations.sh` (and `script/get_python_translations.sh`
  for Django's `.po` files) pull Lokalise's `master` branch, which doesn't get new
  keys, so a pull drops the keys added since. Run them only when asked, and keep
  the keys the legacy UI still uses. They read `lokalise.yml` in `backend/` (see
  `lokalise.yml.example`), not the repository-root copy.

## Checks

```sh
pnpm lint
pnpm test
```

- `pnpm test` runs legacy Jasmine tests through Puppeteer/Chrome. Django
  must already serve `/angular_js_tests/` with debug enabled on localhost:8000
  (preferred) or localhost:80 (fallback).
- `pnpm lint` covers ESLint, Stylelint, and template formatting; pre-commit alone
  does not replace it. Run the relevant checks for scripts, styles, and partials.
- For tile or browser-security issues, also read the
  [Docker/proxy guide](../../../../docker/AGENTS.md). Proxy headers affect both UIs.
