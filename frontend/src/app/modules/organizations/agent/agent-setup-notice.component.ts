import { ChangeDetectionStrategy, Component, input } from '@angular/core'
import { TranslocoDirective } from '@jsverse/transloco'
import { MaterialImports } from '@seed/materials'

/**
 * A notice that the agent can't be used until a SEED administrator sets it up, with the steps they take (an ordered
 * list) as its content. A labelled region, whose heading names it.
 */
@Component({
  selector: 'seed-agent-setup-notice',
  templateUrl: './agent-setup-notice.component.html',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [MaterialImports, TranslocoDirective],
})
export class AgentSetupNoticeComponent {
  heading = input.required<string>()
  // What the server said, if it did, before the steps
  message = input<string | null | undefined>(null)
}
