import type { OnInit } from '@angular/core'
import { ChangeDetectionStrategy, Component, inject } from '@angular/core'
import { FormControl, FormGroup, ReactiveFormsModule, Validators } from '@angular/forms'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { TranslocoDirective } from '@jsverse/transloco'
import { type ColumnMappingProfile, ColumnMappingProfileService } from '@seed/api'
import { ModalHeaderComponent } from '@seed/components'
import { MaterialImports } from '@seed/materials'

@Component({
  selector: 'seed-column-mappings-rename-modal',
  templateUrl: './rename-modal.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [MaterialImports, ModalHeaderComponent, ReactiveFormsModule, TranslocoDirective],
})
export class RenameModalComponent implements OnInit {
  private _columnMappingProfileService = inject(ColumnMappingProfileService)
  private _dialogRef = inject(MatDialogRef<RenameModalComponent>)
  errorMessage: string
  inProgress = false
  profile: ColumnMappingProfile
  form = new FormGroup({
    name: new FormControl('', [Validators.required]),
  })
  data = inject(MAT_DIALOG_DATA) as { profile: ColumnMappingProfile; org_id: number }

  ngOnInit(): void {
    this.profile = this.data.profile
    this.form.get('name').setValue(this.profile.name)
  }

  onSubmit() {
    this.profile.name = this.form.get('name').value
    this._columnMappingProfileService.update(this.data.org_id, this.profile).subscribe(() => {
      this.close()
    })
  }

  close() {
    this._dialogRef.close()
  }
}
