import { ChangeDetectionStrategy, Component, ViewEncapsulation } from '@angular/core'
import { TranslocoDirective } from '@jsverse/transloco'
import { PageComponent } from '@seed/components'

@Component({
  selector: 'seed-contact',
  templateUrl: './contact.component.html',
  encapsulation: ViewEncapsulation.None,
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [PageComponent, TranslocoDirective],
})
export class ContactComponent {}
