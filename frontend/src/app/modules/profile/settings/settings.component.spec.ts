import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { BehaviorSubject, Subject } from 'rxjs'
import type { Mock } from 'vitest'
import type { CurrentUser } from '@seed/api'
import { UserService } from '@seed/api'
import type { Scheme } from '@seed/services'
import { ConfigService } from '@seed/services'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { ProfileSettingsComponent } from './settings.component'

describe('ProfileSettingsComponent', () => {
  let fixture: ComponentFixture<ProfileSettingsComponent>
  let config$: BehaviorSubject<{ scheme: Scheme }>
  let save$: Subject<CurrentUser>
  let updateColorScheme: Mock
  let showSuccess: Mock

  const options = () => Array.from((fixture.nativeElement as HTMLElement).querySelectorAll<HTMLButtonElement>('mat-button-toggle button'))
  const isDisabled = (option: HTMLButtonElement) => option.getAttribute('aria-disabled') === 'true'
  const selected = () => options().find((option) => option.getAttribute('aria-checked') === 'true')?.textContent.trim()
  const select = async (label: string) => {
    options()
      .find((option) => option.textContent.trim() === label)
      .click()
    await fixture.whenStable()
  }

  beforeEach(async () => {
    config$ = new BehaviorSubject<{ scheme: Scheme }>({ scheme: 'auto' })
    save$ = new Subject<CurrentUser>()
    updateColorScheme = vi.fn().mockName('updateColorScheme').mockReturnValue(save$)
    showSuccess = vi.fn().mockName('success')

    await TestBed.configureTestingModule({
      imports: [ProfileSettingsComponent, MatIconTestingModule, getTranslocoTestingModule()],
      providers: [
        { provide: UserService, useValue: { updateColorScheme } },
        {
          provide: ConfigService,
          useValue: {
            config$,
            set config(config: { scheme: Scheme }) {
              config$.next(config)
            },
          },
        },
        { provide: SnackBarService, useValue: { success: showSuccess } },
      ],
    }).compileComponents()

    fixture = TestBed.createComponent(ProfileSettingsComponent)
    fixture.autoDetectChanges()
    await fixture.whenStable()
  })

  it('offers every scheme, and shows the current one rather than the one that Auto resolves to', () => {
    expect(options().map((option) => option.textContent.trim())).toEqual(['Auto', 'Light', 'Dark'])
    expect(selected()).toBe('Auto')
  })

  it('applies the selected scheme right away, and saves it', async () => {
    await select('Dark')

    expect(config$.value).toEqual({ scheme: 'dark' })
    expect(updateColorScheme).toHaveBeenCalledExactlyOnceWith('dark')
    expect(options().every(isDisabled)).toBe(true)
    expect(options().some((option) => option.disabled)).toBe(false) // which would lose the keyboard focus
    expect(showSuccess).not.toHaveBeenCalled()

    save$.next({ color_scheme: 'dark' } as CurrentUser)
    save$.complete()
    await fixture.whenStable()

    expect(selected()).toBe('Dark')
    expect(options().some(isDisabled)).toBe(false)
    expect(showSuccess).toHaveBeenCalledExactlyOnceWith('Changes Saved')
  })

  it('goes back to the previous scheme when the save fails', async () => {
    await select('Light')
    expect(selected()).toBe('Light')

    save$.error(new Error('Save failed'))
    await fixture.whenStable()

    expect(config$.value).toEqual({ scheme: 'auto' })
    expect(selected()).toBe('Auto')
    expect(options().some(isDisabled)).toBe(false)
    expect(showSuccess).not.toHaveBeenCalled()
  })

  it('still saves the selection when the user leaves the page', async () => {
    await select('Dark')
    fixture.destroy()

    expect(save$.observed).toBe(true)
  })
})
