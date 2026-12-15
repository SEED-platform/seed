import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { MatDialog } from '@angular/material/dialog'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import { Router } from '@angular/router'
import { of } from 'rxjs'
import type { Label, Organization } from '@seed/api'
import { AuditTemplateService, CycleService, ConfigService as DeploymentConfigService, InventoryService } from '@seed/api'
import { ConfigService, ConfirmationService } from '@seed/services'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import type { GenericView } from 'app/modules/inventory/inventory.types'
import type { DetailActionSection } from './header.component'
import { HeaderComponent } from './header.component'

describe('HeaderComponent', () => {
  let fixture: ComponentFixture<HeaderComponent>
  let component: HeaderComponent

  const label = (id: number, name: string, show_in_list: boolean) =>
    ({ id, name, color: 'blue', organization_id: 1, show_in_list, is_applied: [10] }) as Label

  const setup = async ({
    type = 'properties',
    labels = [],
    org = {},
    history = [],
    salesforce = true,
  }: {
    type?: 'properties' | 'taxlots';
    labels?: Label[];
    org?: Partial<Organization>;
    history?: unknown[];
    salesforce?: boolean;
  } = {}) => {
    await TestBed.configureTestingModule({
      imports: [HeaderComponent, MatIconTestingModule, getTranslocoTestingModule()],
      providers: [
        { provide: AuditTemplateService, useValue: {} },
        { provide: ConfigService, useValue: { gridTheme$: of(null) } },
        { provide: ConfirmationService, useValue: {} },
        { provide: CycleService, useValue: {} },
        { provide: DeploymentConfigService, useValue: { config$: of({ integrations: { salesforce } }) } },
        { provide: InventoryService, useValue: {} },
        { provide: MatDialog, useValue: {} },
        { provide: Router, useValue: {} },
        { provide: SnackBarService, useValue: {} },
      ],
    }).compileComponents()

    fixture = TestBed.createComponent(HeaderComponent)
    component = fixture.componentInstance
    const inventory = { access_level_instance: { path: {} } }
    fixture.componentRef.setInput('org', { id: 1, access_level_names: ['root'], ...org })
    fixture.componentRef.setInput('type', type)
    fixture.componentRef.setInput('labels', labels)
    fixture.componentRef.setInput('profiles', [])
    fixture.componentRef.setInput('selectedView', { id: 10, cycle: { id: 2, name: '2023' } })
    fixture.componentRef.setInput('views', [{ id: 10, cycle: { id: 2, name: '2023' } }] as GenericView[])
    fixture.componentRef.setInput('view', { state: {}, property: inventory, taxlot: inventory, history, cycle: { id: 2 } })
    fixture.detectChanges()
  }

  const sectionIds = () => component.actionSections.map((section) => section.id)
  const section = (id: string): DetailActionSection => component.actionSections.find((candidate) => candidate.id === id)
  const itemNames = (id: string) => section(id).items.map((item) => item.name)

  describe('labels', () => {
    // "Show in list" is about the inventory list; the legacy detail page shows every label applied to the record
    it('shows every applied label, including those that are not shown in the inventory list', async () => {
      await setup({ labels: [label(1, 'Shown in list', true), label(2, 'Hidden in list', false)] })

      const shown = Array.from((fixture.nativeElement as HTMLElement).querySelectorAll('seed-label')).map((el) => el.textContent.trim())

      expect(shown).toEqual(['Shown in list', 'Hidden in list'])
    })

    it('has no Labels row when no label is applied', async () => {
      await setup({ labels: [] })

      const element = fixture.nativeElement as HTMLElement
      expect(element.querySelector('seed-label')).toBeNull()
      expect(element.textContent).not.toContain('Labels')
    })
  })

  describe('Actions menu sections', () => {
    it('groups property actions like the inventory list: Labels first, then the actions without a group, then groups alphabetically', async () => {
      await setup()

      expect(component.actionSections.map(({ id, heading }) => [id, heading])).toEqual([
        ['labels', 'Labels'],
        ['general', undefined],
        ['analyses', 'Analyses'],
        ['audit-template', 'Audit Template'],
        ['building-sync', 'BuildingSync'],
        ['espm', 'ESPM'],
        ['groups', 'Groups'],
        ['merge', 'Merge'],
        ['ubid', 'UBID'],
      ])
      expect(itemNames('labels')).toEqual(['Add / Remove'])
      expect(itemNames('general')).toEqual(['Only Show Populated Columns'])
      expect(itemNames('audit-template')).toEqual(['Export', 'Export File (XML)', 'Update'])
      expect(itemNames('building-sync')).toEqual(['Export', 'Export (Excel)', 'Update'])
      expect(itemNames('ubid')).toEqual(['Add / Update'])
    })

    it('leaves out the groups that only apply to properties for tax lots, as the inventory list does', async () => {
      await setup({ type: 'taxlots' })

      expect(sectionIds()).toEqual(['labels', 'general', 'groups', 'merge', 'ubid'])
    })

    it('offers to unmerge only a record that has been merged', async () => {
      await setup({ history: [{}] })
      expect(itemNames('merge')).toEqual(['Merge and Link Matches'])

      TestBed.resetTestingModule()
      await setup({ history: [{}, {}] })
      expect(itemNames('merge')).toEqual(['Merge and Link Matches', 'Unmerge Last'])
    })

    it('lists Salesforce, before UBID, only for properties of an organization with the Salesforce integration', async () => {
      await setup({ org: { salesforce_enabled: true } })
      expect(sectionIds().slice(-3)).toEqual(['merge', 'salesforce', 'ubid'])
      expect(itemNames('salesforce')).toEqual(['Update'])

      TestBed.resetTestingModule()
      await setup({ org: { salesforce_enabled: false } })
      expect(sectionIds()).not.toContain('salesforce')

      TestBed.resetTestingModule()
      await setup({ org: { salesforce_enabled: true }, salesforce: false })
      expect(sectionIds()).not.toContain('salesforce')

      TestBed.resetTestingModule()
      await setup({ type: 'taxlots', org: { salesforce_enabled: true } })
      expect(sectionIds()).not.toContain('salesforce')
    })

    // bb_salesforce_enabled is for the portfolio summary's Salesforce features
    it('leaves out Salesforce when only Building Benchmarking Salesforce is enabled', async () => {
      await setup({ org: { salesforce_enabled: false, bb_salesforce_enabled: true } })

      expect(sectionIds()).not.toContain('salesforce')
    })

    it('disables the Audit Template actions the organization is not set up for', async () => {
      await setup({ org: { audit_template_user: '' } })
      const disabled = () => section('audit-template').items.map((item) => item.disabled)

      expect(disabled()).toEqual([true, false, true])

      TestBed.resetTestingModule()
      await setup({ org: { audit_template_user: 'at-user', audit_template_sync_enabled: false } })
      expect(disabled()).toEqual([false, false, true])

      TestBed.resetTestingModule()
      await setup({ org: { audit_template_user: 'at-user', audit_template_sync_enabled: true } })
      expect(disabled()).toEqual([false, false, false])
    })
  })

  describe('Actions menu', () => {
    const openMenu = async () => {
      const trigger = (fixture.nativeElement as HTMLElement).querySelector<HTMLButtonElement>('button[aria-labelledby~="detail-actions-label"]')
      trigger.click()
      fixture.detectChanges()
      await fixture.whenStable()
      return document.querySelector<HTMLElement>('.mat-mdc-menu-panel')
    }

    afterEach(() => {
      for (const overlay of Array.from(document.querySelectorAll('.cdk-overlay-container'))) {
        overlay.innerHTML = ''
      }
    })

    it('lists each section under its heading, which labels the group of its actions', async () => {
      await setup()

      const panel = await openMenu()

      const groups = Array.from(panel.querySelectorAll('[role="group"]')).map((group) => {
        const heading = document.getElementById(group.getAttribute('aria-labelledby'))
        return [heading.textContent.trim(), Array.from(group.querySelectorAll('button')).map((button) => button.textContent.trim())]
      })
      expect(groups).toEqual([
        ['Labels', ['Add / Remove']],
        ['Analyses', ['Run']],
        ['Audit Template', ['Export', 'Export File (XML)', 'Update']],
        ['BuildingSync', ['Export', 'Export (Excel)', 'Update']],
        ['ESPM', ['Update']],
        ['Groups', ['Add / Remove']],
        ['Merge', ['Merge and Link Matches']],
        ['UBID', ['Add / Update']],
      ])
      expect(panel.querySelectorAll('mat-divider').length).toBe(component.actionSections.length - 1)
      expect(panel.textContent).toContain('Only Show Populated Columns')
    })

    it('runs the action of the item that is clicked', async () => {
      await setup()
      // vi.spyOn calls through by default, which would open a dialog
      const openLabelsModal = vi.spyOn(component, 'openLabelsModal').mockReturnValue(undefined)
      const openUbidModal = vi.spyOn(component, 'openUbidModal').mockReturnValue(undefined)
      const panel = await openMenu()

      const labelsGroup = panel.querySelector('[role="group"]')
      labelsGroup.querySelector('button').click()

      expect(openLabelsModal).toHaveBeenCalledTimes(1)
      expect(openUbidModal).not.toHaveBeenCalled()
    })
  })
})
