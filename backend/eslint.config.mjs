import { fixupPluginRules } from '@eslint/compat';
import js from '@eslint/js';
import stylistic from '@stylistic/eslint-plugin';
import { defineConfig, globalIgnores } from 'eslint/config';
import preferArrow from 'eslint-plugin-prefer-arrow';
import globals from 'globals';

export default defineConfig(
  globalIgnores(['seed/static/seed/js/decorators/*']),
  {
    files: ['seed/{docs,static}/**/*.js'],
    extends: [
      js.configs.recommended,
      stylistic.configs.customize({
        arrowParens: true,
        braceStyle: '1tbs',
        commaDangle: 'never',
        jsx: false,
        quoteProps: 'as-needed',
        semi: true
      })
    ],
    languageOptions: {
      ecmaVersion: 2024,
      sourceType: 'script',
      globals: {
        ...globals.browser,
        ...globals.jquery,
        Chart: 'readonly',
        SEED: 'readonly',
        Spinner: 'readonly',
        Terraformer: 'readonly',
        UniqueBuildingIdentification: 'readonly',
        _: 'readonly',
        angular: 'readonly',
        angularDragula: 'readonly',
        dimple: 'readonly',
        moment: 'readonly',
        ol: 'readonly',
        pluralize: 'readonly',
        qq: 'readonly',
        saveAs: 'readonly'
      }
    },
    plugins: {
      // The plugin predates ESLint 10; the wrapper restores the context API its fixer uses
      'prefer-arrow': fixupPluginRules(preferArrow)
    },
    rules: {
      // eslint:recommended, with the stricter options airbnb-base used
      'no-cond-assign': ['error', 'always'],
      'no-unsafe-optional-chaining': ['error', { disallowArithmeticOperators: true }],
      'no-unused-vars': ['error', { caughtErrors: 'none', ignoreRestSiblings: true }],
      'no-useless-assignment': 'off',
      'valid-typeof': ['error', { requireStringLiterals: true }],

      // Bug-catching airbnb-base rules that eslint:recommended lacks
      'array-callback-return': ['error', { allowImplicit: true }],
      curly: ['error', 'multi-line'],
      eqeqeq: ['error', 'always', { null: 'ignore' }],
      'func-names': 'warn',
      'new-cap': ['error', { capIsNew: false }],
      'no-await-in-loop': 'error',
      'no-bitwise': 'error',
      'no-caller': 'error',
      'no-eval': 'error',
      'no-extend-native': 'error',
      'no-implied-eval': 'error',
      'no-inner-declarations': 'error',
      'no-loop-func': 'error',
      'no-new-func': 'error',
      'no-new-wrappers': 'error',
      'no-promise-executor-return': 'error',
      'no-return-assign': ['error', 'always'],
      'no-script-url': 'error',
      'no-self-compare': 'error',
      'no-template-curly-in-string': 'error',
      'no-throw-literal': 'error',
      'no-unreachable-loop': 'error',
      'no-unused-expressions': 'error',
      'no-var': 'error',
      'prefer-promise-reject-errors': ['error', { allowEmptyReject: true }],
      radix: 'error',

      // Autofixable airbnb-base style rules
      'arrow-body-style': 'error',
      'dot-notation': 'error',
      'no-else-return': ['error', { allowElseIf: false }],
      'no-lonely-if': 'error',
      'no-undef-init': 'error',
      'no-unneeded-ternary': ['error', { defaultAssignment: false }],
      'no-useless-rename': 'error',
      'no-useless-return': 'error',
      'one-var': ['error', 'never'],
      'operator-assignment': 'error',
      'prefer-arrow-callback': 'error',
      'prefer-const': ['error', { ignoreReadBeforeAssign: true }],
      'prefer-exponentiation-operator': 'error',
      'prefer-object-spread': 'error',
      'prefer-template': 'error',
      yoda: 'error',

      // SEED-specific rules
      'func-style': ['error', 'declaration', { allowArrowFunctions: true }],
      'no-restricted-globals': [
        'error',
        { name: 'isFinite', message: 'Use Number.isFinite instead' },
        { name: 'isNaN', message: 'Use Number.isNaN instead' }
      ],
      'no-restricted-properties': [
        'error',
        { object: 'window', property: 'isFinite', message: 'Use Number.isFinite instead' },
        { object: 'window', property: 'isNaN', message: 'Use Number.isNaN instead' },
        { object: 'self', property: 'isFinite', message: 'Use Number.isFinite instead' },
        { object: 'self', property: 'isNaN', message: 'Use Number.isNaN instead' }
      ],
      'no-restricted-syntax': ['error', 'LabeledStatement', 'WithStatement'],
      'no-sequences': 'error',
      'object-shorthand': ['error', 'properties'],
      'prefer-arrow/prefer-arrow-functions': ['error', { singleReturnOnly: true }],

      // Formatting: airbnb-base settings where customize() differs
      '@stylistic/indent': ['error', 2, { SwitchCase: 1, offsetTernaryExpressions: false }],
      '@stylistic/indent-binary-ops': 'off',
      '@stylistic/list-style': 'off', // the rules below cover it
      '@stylistic/max-len': ['warn', {
        code: 200,
        tabWidth: 2,
        ignoreUrls: true,
        ignoreComments: true,
        ignoreRegExpLiterals: true,
        ignoreStrings: true,
        ignoreTemplateLiterals: true
      }],
      '@stylistic/max-statements-per-line': 'off',
      '@stylistic/multiline-ternary': 'off',
      '@stylistic/no-mixed-operators': ['error', {
        groups: [['%', '**'], ['%', '+'], ['%', '-'], ['%', '*'], ['%', '/'], ['/', '*'], ['&', '|', '<<', '>>', '>>>'], ['==', '!=', '===', '!=='], ['&&', '||']],
        allowSamePrecedence: false
      }],
      '@stylistic/operator-linebreak': ['error', 'after'],
      '@stylistic/quotes': ['error', 'single', { avoidEscape: true }],
      '@stylistic/wrap-iife': ['error', 'outside'],

      // Formatting: airbnb-base rules that customize() does not enable
      '@stylistic/array-bracket-spacing': 'error',
      '@stylistic/function-call-argument-newline': ['error', 'consistent'],
      '@stylistic/function-call-spacing': 'error',
      '@stylistic/function-paren-newline': ['error', 'multiline-arguments'],
      '@stylistic/implicit-arrow-linebreak': 'error',
      '@stylistic/newline-per-chained-call': ['error', { ignoreChainWithDepth: 4 }],
      '@stylistic/no-confusing-arrow': 'error',
      '@stylistic/no-extra-semi': 'error',
      '@stylistic/nonblock-statement-body-position': 'error',
      '@stylistic/object-curly-newline': ['error', { minProperties: 4, multiline: true, consistent: true }],
      '@stylistic/object-curly-spacing': ['error', 'always'],
      '@stylistic/object-property-newline': ['error', { allowAllPropertiesOnSameLine: true }],
      '@stylistic/one-var-declaration-per-line': ['error', 'always'],
      '@stylistic/semi-style': 'error',
      '@stylistic/switch-colon-spacing': 'error'
    }
  },
  {
    files: [
      'seed/static/seed/js/controllers/data_quality_modal_controller.js',
      'seed/static/seed/js/directives/sdScrollSync.js',
      'seed/static/seed/js/services/search_service.js'
    ],
    rules: {
      'func-names': 'off'
    }
  },
  {
    files: ['seed/static/seed/tests/**/*.js'],
    languageOptions: {
      globals: {
        ...globals.jasmine,
        inject: 'readonly',
        module: 'readonly'
      }
    },
    rules: {
      'no-global-assign': ['error', { exceptions: ['confirm'] }],
      // Some specs inject never-assigned placeholder mocks
      'no-unassigned-vars': 'off'
    }
  }
);
