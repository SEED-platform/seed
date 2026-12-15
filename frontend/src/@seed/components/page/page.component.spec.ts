import { ChangeDetectionStrategy, Component } from '@angular/core'
import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { provideRouter } from '@angular/router'
import { LoadingService } from '@seed/services'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { PageComponent } from './page.component'

@Component({
  selector: 'seed-on-push-host',
  template: '<seed-page [config]="{ title: \'Test\' }"><p id="content">Content</p></seed-page>',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [PageComponent],
})
class OnPushHostComponent {}

describe('PageComponent', () => {
  let fixture: ComponentFixture<OnPushHostComponent>
  let loadingService: LoadingService

  const createPage = async () => {
    fixture = TestBed.createComponent(OnPushHostComponent)
    fixture.autoDetectChanges()
    await fixture.whenStable()
  }
  const isContentHidden = () => (fixture.nativeElement as HTMLElement).querySelector('#content').closest('.opacity-0') !== null

  beforeEach(() => {
    TestBed.configureTestingModule({
      imports: [OnPushHostComponent, getTranslocoTestingModule()],
      providers: [provideRouter([])],
    })
    loadingService = TestBed.inject(LoadingService)
  })

  it('shows the content of an OnPush page once the requests that were running when it opened finish', async () => {
    loadingService.show()
    await createPage()
    expect(isContentHidden()).toBe(true)

    loadingService.hide()
    await fixture.whenStable()
    expect(isContentHidden()).toBe(false)
  })

  it('does not hide the content again for later requests', async () => {
    await createPage()
    expect(isContentHidden()).toBe(false)

    loadingService.show()
    await fixture.whenStable()
    expect(isContentHidden()).toBe(false)
  })
})
