// @ts-check
import cspellESLintPluginRecommended from '@cspell/eslint-plugin/recommended'
import eslint from '@eslint/js'
import stylistic from '@stylistic/eslint-plugin'
import angular from 'angular-eslint'
import { defineConfig } from 'eslint/config'
import { createTypeScriptImportResolver } from 'eslint-import-resolver-typescript'
import { importX } from 'eslint-plugin-import-x'
import unusedImports from 'eslint-plugin-unused-imports'
import tseslint from 'typescript-eslint'

export default defineConfig(
  cspellESLintPluginRecommended,
  {
    files: ['**/*.ts', '**/*.mts'],
    extends: [
      eslint.configs.recommended,
      tseslint.configs.strictTypeChecked,
      tseslint.configs.stylisticTypeChecked,
      angular.configs.tsRecommended,
      importX.flatConfigs.recommended,
      importX.flatConfigs.typescript,
      stylistic.configs.customize({
        arrowParens: true,
        braceStyle: '1tbs',
        commaDangle: 'always-multiline',
        indent: 2,
        jsx: false,
        quoteProps: 'as-needed',
        semi: false,
      }),
    ],
    languageOptions: {
      parserOptions: {
        projectService: true,
        tsconfigRootDir: import.meta.dirname,
      },
    },
    plugins: {
      'unused-imports': unusedImports,
    },
    settings: {
      'import-x/resolver-next': [
        createTypeScriptImportResolver({ project: import.meta.dirname }),
      ],
    },
    processor: angular.processInlineTemplates,
    rules: {
      '@angular-eslint/component-selector': ['error', {
        type: 'element',
        prefix: ['seed', 'auth', 'layout'],
        style: 'kebab-case',
      }],
      // Existing Eager components retain pre-v22 change detection behavior.
      '@angular-eslint/prefer-on-push-component-change-detection': 'off',
      '@stylistic/lines-between-class-members': 'off',
      // Prettier wraps call arguments its own way
      '@stylistic/list-style': ['error', { overrides: { '()': 'off' } }],
      '@stylistic/member-delimiter-style': ['error', {
        multiline: {
          delimiter: 'semi',
          requireLast: true,
        },
        singleline: {
          delimiter: 'semi',
          requireLast: false,
        },
        multilineDetection: 'brackets',
      }],
      '@stylistic/quotes': ['error', 'single', {
        avoidEscape: true,
      }],
      '@stylistic/type-annotation-spacing': 'error',
      '@typescript-eslint/consistent-type-definitions': ['error', 'type'],
      '@typescript-eslint/consistent-type-imports': 'error',
      '@typescript-eslint/member-ordering': ['error', {
        default: [
          'signature',
          'field',
          'constructor',
          'accessor',
          'static-method',
          'decorated-method',
          'public-method',
          'private-method',
          'method'
        ]
      }],
      '@typescript-eslint/naming-convention': ['error', {
        selector: 'variableLike',
        modifiers: ['unused'],
        format: ['camelCase'],
        leadingUnderscore: 'require'
      }, {
        selector: 'memberLike',
        modifiers: ['private'],
        format: ['camelCase'],
        leadingUnderscore: 'require'
      }],
      '@typescript-eslint/no-extraneous-class': 'off',
      '@typescript-eslint/no-for-in-array': 'error',
      '@typescript-eslint/no-non-null-assertion': 'error',
      '@typescript-eslint/no-unused-vars': 'off',
      // Enable later
      '@typescript-eslint/no-useless-default-assignment': 'off',
      '@typescript-eslint/no-use-before-define': 'error',
      '@typescript-eslint/prefer-for-of': 'error',
      '@typescript-eslint/restrict-template-expressions': ['error', {
        allowNumber: true,
      }],
      'import-x/no-empty-named-blocks': 'error',
      'import-x/no-extraneous-dependencies': 'error',
      'import-x/no-mutable-exports': 'error',
      'import-x/no-useless-path-segments': ['error', {
        noUselessIndex: true,
      }],
      'import-x/order': ['error', {
        alphabetize: {
          order: 'asc',
          orderImportKind: 'asc',
          caseInsensitive: true,
        },
        groups: [
          'builtin',
          'external',
          'internal',
          'parent',
          'sibling',
          'index',
          'object',
        ],
        'newlines-between': 'never',
      }],
      'no-restricted-syntax': ['error', {
        selector: "CallExpression[callee.property.name='forEach']",
        message: 'Prefer for...of instead of Array.forEach',
      }],
      'no-sequences': ['error', {
        allowInParentheses: false,
      }],
      'object-shorthand': 'error',
      'prefer-template': 'error',
      '@stylistic/semi-style': ['error', 'first'],
      'sort-imports': ['error', {
        ignoreCase: true,
        ignoreDeclarationSort: true,
      }],
      'unused-imports/no-unused-imports': 'error',
      // TODO enable (or remove) after enable strict
      '@typescript-eslint/no-unnecessary-boolean-literal-compare': 'off',
      '@typescript-eslint/no-unnecessary-condition': 'off',
      '@typescript-eslint/prefer-nullish-coalescing': 'off',
      // TODO
      '@typescript-eslint/unbound-method': 'off',
      // Added to strictTypeChecked in typescript-eslint 8.73. It flags the object literals that Angular
      // Material, CDK, forms, and ag-grid APIs document (e.g., `dialog.open(Component, { data })`).
      '@typescript-eslint/no-unsafe-class-instance-assignment': 'off',
      'camelcase': 'off',
    },
  },
  {
    files: ['**/*.d.ts'],
    rules: {
      '@typescript-eslint/consistent-type-definitions': 'off',
      '@typescript-eslint/no-explicit-any': 'off',
    },
  },
  {
    // Angular 20.2+ marks the entire legacy trigger-based animation DSL as deprecated.
    // Keep the deprecation rule active project-wide, but don't block lint on the files
    // that intentionally encapsulate the existing animation layer until a full
    // animate.enter/animate.leave migration is scheduled.
    files: [
      'src/@seed/animations/**/*.ts',
      'src/@seed/components/alert/alert.component.ts',
      'src/@seed/components/card/card.component.ts',
      'src/@seed/components/drawer/drawer.component.ts',
      'src/@seed/components/masonry/masonry.component.ts',
      'src/@seed/components/navigation/horizontal/horizontal.component.ts',
      'src/@seed/components/navigation/vertical/components/collapsible/collapsible.component.ts',
      'src/@seed/components/navigation/vertical/vertical.component.ts',
      'src/app/app.config.ts',
      'src/app/modules/auth/confirmation-required/confirmation-required.component.ts',
      'src/app/modules/auth/forgot-password/forgot-password.component.ts',
      'src/app/modules/auth/reset-password/reset-password.component.ts',
      'src/app/modules/auth/sign-in/sign-in.component.ts',
      'src/app/modules/auth/sign-up/sign-up.component.ts',
    ],
    rules: {
      '@typescript-eslint/no-deprecated': 'off',
    },
  },
  {
    files: ['**/*.html'],
    extends: [
      angular.configs.templateRecommended,
      angular.configs.templateAccessibility,
    ],
    rules: {
      '@angular-eslint/template/prefer-control-flow': 'error',
      // TODO
      '@angular-eslint/template/click-events-have-key-events': 'off',
      '@angular-eslint/template/interactive-supports-focus': 'off',
    },
  },
)
