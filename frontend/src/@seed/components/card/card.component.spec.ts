import { Component, signal } from '@angular/core'
import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { CardComponent } from './card.component'

@Component({
  selector: 'seed-card-host',
  template: `
    <seed-card [count]="count()" [flush]="flush()" [subtitle]="subtitle()" [title]="title()" [titleIcon]="titleIcon()">
      @if (showActions()) {
        <div id="actions" seedCardActions><button type="button">Edit</button></div>
      }
      <p id="content">Content</p>
      @if (showFooter()) {
        <div id="footer" seedCardFooter><button type="button">Save</button></div>
      }
    </seed-card>
  `,
  imports: [CardComponent],
})
class CardHostComponent {
  count = signal<number | undefined>(undefined)
  flush = signal(false)
  showActions = signal(false)
  showFooter = signal(false)
  subtitle = signal<string | undefined>(undefined)
  title = signal<string | undefined>(undefined)
  titleIcon = signal<string | undefined>(undefined)
}

describe('CardComponent', () => {
  let fixture: ComponentFixture<CardHostComponent>
  let host: CardHostComponent

  const card = () => (fixture.nativeElement as HTMLElement).querySelector('seed-card')
  const header = () => card().querySelector('.card-header')
  const render = async () => {
    fixture.detectChanges()
    await fixture.whenStable()
  }

  beforeEach(async () => {
    TestBed.configureTestingModule({ imports: [CardHostComponent] })
    fixture = TestBed.createComponent(CardHostComponent)
    host = fixture.componentInstance
    await render()
  })

  it('renders an empty header and the content in the padded body when there is no title or actions', () => {
    expect(header().children.length).toBe(0)
    expect(card().querySelector('.card-body #content')).not.toBeNull()
    expect(card().classList).not.toContain('card-flush')
  })

  it('renders the title, subtitle, and icon in the header', async () => {
    host.title.set('Members')
    host.subtitle.set('Everyone in this organization')
    host.titleIcon.set('fa-solid:users')
    await render()

    expect(header().querySelector('.card-title').textContent.trim()).toBe('Members')
    expect(header().querySelector('.card-subtitle').textContent.trim()).toBe('Everyone in this organization')
    expect(header().querySelector('mat-icon.card-title-icon')).not.toBeNull()
  })

  it('shows the count after the title only when it is above 0', async () => {
    host.title.set('Property Elements')
    host.count.set(0)
    await render()
    expect(header().querySelector('.card-title').textContent.trim()).toBe('Property Elements')

    host.count.set(3)
    await render()
    // The header's gap spaces the count from the title
    const parts = Array.from(header().querySelectorAll('.card-title span')).map((span) => span.textContent.trim())
    expect(parts).toEqual(['Property Elements', '(3)'])
  })

  it('omits the subtitle and icon when only a title is set', async () => {
    host.title.set('Members')
    await render()

    expect(header().querySelector('.card-subtitle')).toBeNull()
    expect(header().querySelector('.card-title-icon')).toBeNull()
  })

  it('does not set the native title attribute, so the card shows no tooltip', async () => {
    host.title.set('Members')
    await render()

    expect(card().hasAttribute('title')).toBe(false)
  })

  it('projects actions into the header without a title', async () => {
    host.showActions.set(true)
    await render()

    expect(header().querySelector(':scope > #actions')).not.toBeNull()
    expect(header().querySelector('.card-heading')).toBeNull()
  })

  it('adds the flush class, which removes the body padding', async () => {
    host.flush.set(true)
    await render()

    expect(card().classList).toContain('card-flush')
  })

  it('projects the footer after the body', async () => {
    host.showFooter.set(true)
    await render()

    const footer = card().querySelector(':scope > #footer')
    expect(footer).not.toBeNull()
    expect(card().querySelector('.card-body').compareDocumentPosition(footer) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })
})
