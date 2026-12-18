import { TestBed } from '@angular/core/testing'
import { TranslocoService } from '@jsverse/transloco'
import { getTranslocoTestingModule } from './transloco-testing'

describe('getTranslocoTestingModule', () => {
  it('should configure English without requiring a translation dictionary', async () => {
    await TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
    }).compileComponents()

    const service = TestBed.inject(TranslocoService)
    expect(service.getDefaultLang()).toBe('en_US')
    expect(service.getActiveLang()).toBe('en_US')
    expect(service.getTranslation('en_US')).toEqual({})
  })

  it('should preload test-specific translations and support interpolation', async () => {
    const translations = { Greeting: 'Hello {{ name }}' }
    await TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule(translations)],
    }).compileComponents()

    const service = TestBed.inject(TranslocoService)
    expect(service.getTranslation('en_US')).toEqual(translations)
    expect(service.translate('Greeting', { name: 'SEED' })).toBe('Hello SEED')
  })

  it('should fill the params into a key that has no translation instead of showing its placeholders', async () => {
    await TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule()],
    }).compileComponents()

    const service = TestBed.inject(TranslocoService)
    expect(service.translate('{{field}} by access level', { field: 'Property Type' })).toBe('Property Type by access level')
    expect(service.translate('{{count}} more', { count: 0 })).toBe('0 more')
    expect(service.translate('Plain text')).toBe('Plain text')
  })

  it('should treat a blank translation as missing, as the catalogs have for keys not yet translated', async () => {
    await TestBed.configureTestingModule({
      imports: [getTranslocoTestingModule({ 'By {{level}}': '' })],
    }).compileComponents()

    expect(TestBed.inject(TranslocoService).translate('By {{level}}', { level: 'X1' })).toBe('By X1')
  })
})
