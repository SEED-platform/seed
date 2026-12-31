import type { OnDestroy, OnInit } from '@angular/core'
import { ChangeDetectionStrategy, Component, inject } from '@angular/core'
import { FormControl, FormGroup, FormsModule, ReactiveFormsModule, Validators } from '@angular/forms'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { TranslocoDirective } from '@jsverse/transloco'
import { catchError, combineLatest, of, Subject, take, takeUntil, tap } from 'rxjs'
import type { AccessLevelInstancesByDepth, AccessLevelsByDepth } from '@seed/api'
import { InventoryService, OrganizationService } from '@seed/api'
import { ModalHeaderComponent } from '@seed/components'
import { MaterialImports } from '@seed/materials'

@Component({
  selector: 'seed-ali-change-modal',
  templateUrl: './ali-change-modal.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [FormsModule, MaterialImports, ModalHeaderComponent, ReactiveFormsModule, TranslocoDirective],
})
export class AliChangeModalComponent implements OnInit, OnDestroy {
  private _dialogRef = inject(MatDialogRef<AliChangeModalComponent>)
  private _organizationService = inject(OrganizationService)
  private _inventoryService = inject(InventoryService)
  private readonly _unsubscribeAll$ = new Subject<void>()

  accessLevelNames: AccessLevelInstancesByDepth['accessLevelNames']
  accessLevelInstancesByDepth: AccessLevelsByDepth = {}
  accessLevelInstances: AccessLevelsByDepth[keyof AccessLevelsByDepth] = []
  // The distinct instances the selected properties are currently in
  currentAliIds: number[] = []

  data = inject(MAT_DIALOG_DATA) as {
    orgId: number;
    viewIds: number[];
  }

  form = new FormGroup({
    access_level: new FormControl<string | null>(null),
    access_level_instance: new FormControl<number | null>(null, Validators.required),
  })

  // Moving every property to the instance they are all already in would do nothing
  get isUnchanged(): boolean {
    return this.currentAliIds.length === 1 && this.currentAliIds[0] === this.form.value.access_level_instance
  }

  ngOnInit(): void {
    this.watchAccessLevel()
    this.getTree()
  }

  getTree() {
    const { orgId, viewIds } = this.data
    // Without the current instances the dialog still works, just with nothing selected
    const currentAliIds$ = this._organizationService.filterAccessLevelsByViews(orgId, 'properties', viewIds).pipe(catchError(() => of([])))
    combineLatest([this._organizationService.accessLevelTree$, this._organizationService.accessLevelInstancesByDepth$, currentAliIds$])
      .pipe(
        tap(([tree, accessLevelsByDepth, currentAliIds]) => {
          this.accessLevelNames = tree.accessLevelNames
          this.accessLevelInstancesByDepth = accessLevelsByDepth
          this.currentAliIds = currentAliIds
          this.getPossibleAccessLevelInstances(this.form.get('access_level')?.value)
          if (this.form.pristine) this.selectCurrentInstance()
        }),
        takeUntil(this._unsubscribeAll$),
      )
      .subscribe()
  }

  // Preselect the instance the properties are in when they share one
  selectCurrentInstance() {
    if (this.currentAliIds.length !== 1) return
    const [aliId] = this.currentAliIds
    const depth = this.accessLevelNames.findIndex((_, d) => this.accessLevelInstancesByDepth[d]?.some(({ id }) => id === aliId))
    if (depth === -1) return
    this.form.controls.access_level.setValue(this.accessLevelNames[depth])
    this.form.controls.access_level_instance.setValue(aliId)
  }

  watchAccessLevel() {
    // update access level instances if the access level changes, and clear an instance from another level
    this.form
      .get('access_level')
      .valueChanges.pipe(
        takeUntil(this._unsubscribeAll$),
        tap((accessLevel) => {
          this.getPossibleAccessLevelInstances(accessLevel)
          this.form.controls.access_level_instance.setValue(null)
        }),
      )
      .subscribe()
  }

  getPossibleAccessLevelInstances(accessLevelName: string): void {
    const depth = this.accessLevelNames.findIndex((name) => name === accessLevelName)
    this.accessLevelInstances = this.accessLevelInstancesByDepth[depth]
  }

  onSubmit() {
    const { orgId, viewIds } = this.data
    const aliId = this.form.get('access_level_instance')?.value
    this._inventoryService
      .movePropertiesToAccessLevelInstance(orgId, aliId, viewIds)
      .pipe(
        take(1),
        tap(() => {
          this.close(true)
        }),
      )
      .subscribe()
  }

  close(success = false) {
    this._dialogRef.close(success)
  }

  ngOnDestroy(): void {
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }
}
