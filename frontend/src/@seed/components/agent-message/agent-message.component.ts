import { NgClass, NgTemplateOutlet } from '@angular/common'
import { ChangeDetectionStrategy, Component, computed, ElementRef, inject, input, signal } from '@angular/core'
import { TranslocoDirective } from '@jsverse/transloco'
import type { AgentRole, AgentSource } from '@seed/api'
import { MaterialImports } from '@seed/materials'
import type { AgentBlock } from './agent-message.utils'
import { createAgentTextParser } from './agent-message.utils'

/**
 * A message in a conversation with the agent. The text is shown as text, never as HTML, since a model's output can't
 * be trusted, and its [1] citations link to the sources listed under it.
 */
@Component({
  selector: 'seed-agent-message',
  templateUrl: './agent-message.component.html',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [MaterialImports, NgClass, NgTemplateOutlet, TranslocoDirective],
})
export class AgentMessageComponent {
  private _host = inject<ElementRef<HTMLElement>>(ElementRef)
  // Keeps what was parsed of a streaming answer, so each token re-parses only the block being written
  private _parse = createAgentTextParser()

  role = input.required<AgentRole>()
  sources = input<AgentSource[]>([])
  text = input('')

  // What a user typed is shown as typed, while an answer's Markdown is formatted
  blocks = computed<AgentBlock[]>(() =>
    this.role() === 'user' ? [{ type: 'paragraph', inlines: [{ type: 'text', text: this.text() }] }] : this._parse(this.text()),
  )
  expandedSources = signal<ReadonlySet<number>>(new Set())
  // Citations of sources that aren't listed (the model can cite any number) stay text
  sourceNumbers = computed(() => new Set(this.sources().map((source) => source.n)))

  isExpanded(n: number): boolean {
    return this.expandedSources().has(n)
  }

  // A page can be missing as well as null
  hasPage(source: AgentSource): boolean {
    return typeof source.page === 'number'
  }

  setExpanded({ n, expanded }: { n: number; expanded: boolean }) {
    const sources = new Set(this.expandedSources())
    if (expanded) {
      sources.add(n)
    } else {
      sources.delete(n)
    }
    this.expandedSources.set(sources)
  }

  // Opens a citation's source and moves focus to it
  showSource(n: number) {
    this.setExpanded({ n, expanded: true })
    this._host.nativeElement.querySelector<HTMLElement>(`[data-source="${n}"]`)?.focus()
  }
}
