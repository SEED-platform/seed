import { ChangeDetectionStrategy, Component, inject } from '@angular/core'
import { ActivatedRoute } from '@angular/router'
import { PageComponent } from '@seed/components'
import { InventoryComponent } from '../../../list/inventory.component'
import { GroupDetailLayoutComponent } from '../group-detail-layout.component'

@Component({
  selector: 'seed-group-properties',
  // The grid follows the header (like on the inventory list) so that it fills the space below it
  template: `
    <seed-page
      [config]="{
        title: 'Properties',
        titleIcon: 'fa-solid:building',
        breadcrumbs: layout.breadcrumbs,
        sideNavToggle: true,
      }"
    ></seed-page>
    <seed-inventory [groupId]="groupId"></seed-inventory>
  `,
  imports: [InventoryComponent, PageComponent],
  changeDetection: ChangeDetectionStrategy.Eager,
  host: { class: 'flex flex-col flex-auto min-h-0' },
})
export class GroupPropertiesComponent {
  layout = inject(GroupDetailLayoutComponent) // parent route component; supplies the breadcrumbs
  groupId = Number.parseInt(inject(ActivatedRoute).parent.snapshot.paramMap.get('groupId'))
}
