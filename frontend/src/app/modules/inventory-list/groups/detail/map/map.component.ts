import { ChangeDetectionStrategy, Component, inject } from '@angular/core'
import { ActivatedRoute } from '@angular/router'
import { PageComponent } from '@seed/components'
import { MapComponent } from '../../../map/map.component'
import { GroupDetailLayoutComponent } from '../group-detail-layout.component'

@Component({
  selector: 'seed-group-map',
  // The map follows the header, like on the inventory list, so that it fills the space below it
  template: `
    <seed-page
      [config]="{
        title: 'Map',
        titleIcon: 'fa-solid:map-location-dot',
        breadcrumbs: layout.breadcrumbs,
        sideNavToggle: true,
      }"
    ></seed-page>
    <seed-inventory-list-map [groupId]="groupId"></seed-inventory-list-map>
  `,
  imports: [MapComponent, PageComponent],
  changeDetection: ChangeDetectionStrategy.Eager,
  host: { class: 'flex flex-col flex-auto min-h-0' },
})
export class GroupMapComponent {
  layout = inject(GroupDetailLayoutComponent) // parent route component; supplies the breadcrumbs
  groupId = Number.parseInt(inject(ActivatedRoute).parent.snapshot.paramMap.get('groupId'))
}
