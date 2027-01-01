import type { OnDestroy, OnInit } from '@angular/core'
import { ChangeDetectionStrategy, Component, inject } from '@angular/core'
import { FormControl, FormGroup, FormsModule, ReactiveFormsModule, Validators } from '@angular/forms'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { TranslocoDirective } from '@jsverse/transloco'
import { combineLatest, Subject, take, takeUntil, tap } from 'rxjs'
import type { AccessLevelInstancesByDepth, AccessLevelsByDepth, InventoryGroup } from '@seed/api'
import { GroupsService, OrganizationService, UserService } from '@seed/api'
import { ModalHeaderComponent } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import { SEEDValidators } from '@seed/validators'

@Component({
  selector: 'seed-inventory-list-groups-form-modal',
  templateUrl: './form-modal.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [FormsModule, MaterialImports, ModalHeaderComponent, ReactiveFormsModule, TranslocoDirective],
})
export class FormModalComponent implements OnDestroy, OnInit {
  private _dialogRef = inject(MatDialogRef<FormModalComponent>)
  private _groupsService = inject(GroupsService)
  private _organizationService = inject(OrganizationService)
  private _userService = inject(UserService)
  private readonly _unsubscribeAll$ = new Subject<void>()

  accessLevelNames: AccessLevelInstancesByDepth['accessLevelNames']
  accessLevelInstancesByDepth: AccessLevelsByDepth = {}
  accessLevelInstances: AccessLevelsByDepth[keyof AccessLevelsByDepth] = []

  data = inject(MAT_DIALOG_DATA) as {
    id: number;
    group: InventoryGroup;
    groups: InventoryGroup[];
    mode: 'create' | 'edit';
    orgId: number;
  }

  existingNames = this.data.groups?.map((g) => g.name).filter((name) => name !== this.data.group?.name) ?? []
  form = new FormGroup({
    name: new FormControl('', [Validators.required, SEEDValidators.uniqueValue(this.existingNames)]),
    access_level: new FormControl<string | null>(null),
    access_level_instance: new FormControl<number | null>(null, Validators.required),
  })

  ngOnInit(): void {
    this.form.patchValue(this.data.group)
    this.getDependencies()
    this.watchAccessLevel()
  }

  watchAccessLevel() {
    // update access level instances if the access level changes
    this.form
      .get('access_level')
      .valueChanges.pipe(
        takeUntil(this._unsubscribeAll$),
        tap((accessLevel) => {
          this.getPossibleAccessLevelInstances(accessLevel)
          // default to first access level instance
          this.form.get('access_level_instance')?.setValue(this.accessLevelInstances[0]?.id)
        }),
      )
      .subscribe()
  }

  getDependencies() {
    combineLatest([
      this._organizationService.accessLevelTree$,
      this._organizationService.accessLevelInstancesByDepth$,
      this._userService.currentUser$,
    ])
      .pipe(
        take(1),
        takeUntil(this._unsubscribeAll$),
        tap(([{ accessLevelNames }, accessLevelsByDepth, { ali_id }]) => {
          this.accessLevelNames = accessLevelNames
          this.accessLevelInstancesByDepth = accessLevelsByDepth
          // suggest the highest access level the user can create groups in, which is their own
          const userLevel = accessLevelNames.find((_, depth) => accessLevelsByDepth[depth]?.some(({ id }) => id === ali_id))
          this.form.get('access_level')?.setValue(this.form.get('access_level')?.value ?? userLevel ?? accessLevelNames[0])
          this.getPossibleAccessLevelInstances(this.form.get('access_level')?.value)
          this.form.get('access_level_instance')?.setValue(this.accessLevelInstances[0]?.id)
        }),
      )
      .subscribe()
  }

  getPossibleAccessLevelInstances(accessLevelName: string): void {
    const depth = this.accessLevelNames.findIndex((name) => name === accessLevelName)
    this.accessLevelInstances = this.accessLevelInstancesByDepth[depth] ?? []
    // show the required error right away when there is nothing to choose
    if (!this.accessLevelInstances.length) this.form.controls.access_level_instance.markAsTouched()
  }

  onCreate() {
    const data = {
      inventory_type: 'Property',
      organization: this.data.orgId,
      name: this.form.value.name,
      access_level_instance: this.form.value.access_level_instance,
    }

    this._groupsService.create(this.data.orgId, data as InventoryGroup).subscribe({
      next: (group) => {
        this._dialogRef.close(group?.id ?? true)
      },
      error: () => {
        this._dialogRef.close(false)
      },
    })
  }

  onEdit() {
    const data = { ...this.data.group, name: this.form.value.name }
    this._groupsService.update(this.data.orgId, this.data.id, data).subscribe({
      next: (group) => {
        this._dialogRef.close(group?.id ?? true)
      },
      error: () => {
        this._dialogRef.close(false)
      },
    })
  }

  dismiss() {
    this._dialogRef.close()
  }

  ngOnDestroy(): void {
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }
}
