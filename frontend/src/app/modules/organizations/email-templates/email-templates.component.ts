import { CommonModule } from '@angular/common'
import type { OnDestroy, OnInit } from '@angular/core'
import { ChangeDetectionStrategy, Component, ElementRef, inject, ViewChild } from '@angular/core'
import { FormControl, FormGroup, ReactiveFormsModule, Validators } from '@angular/forms'
import { MatDialog } from '@angular/material/dialog'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import { NgxWigComponent, NgxWigModule } from 'ngx-wig'
import { filter, map, Subject, switchMap, takeUntil, tap } from 'rxjs'
import { type EmailTemplate, PostOfficeService, UserService } from '@seed/api'
import { ActionButtonComponent, CardComponent, DeleteModalComponent, MODAL_WIDTH, NotFoundComponent, PageComponent } from '@seed/components'
import { MaterialImports } from '@seed/materials'
import { naturalSort } from '@seed/utils'
import { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { FormModalComponent } from './modal/form-modal.component'
import { sanitizeEmailHtml } from './sanitize-email-html'

@Component({
  selector: 'seed-organizations-email-templates',
  templateUrl: './email-templates.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [
    ActionButtonComponent,
    CardComponent,
    CommonModule,
    MaterialImports,
    NgxWigModule,
    NotFoundComponent,
    PageComponent,
    ReactiveFormsModule,
    TranslocoDirective,
  ],
})
export class EmailTemplatesComponent implements OnDestroy, OnInit {
  private _dialog = inject(MatDialog)
  private _orgId: number
  private _postOfficeService = inject(PostOfficeService)
  private _snackBarService = inject(SnackBarService)
  private _transloco = inject(TranslocoService)
  private _userService = inject(UserService)
  private readonly _unsubscribeAll$ = new Subject<void>()
  helpOpened = false

  // ngx-wig's editable area (role="textbox") has no accessible name; point it at the visible "Content" label
  @ViewChild(NgxWigComponent, { read: ElementRef }) set contentEditor(ref: ElementRef<HTMLElement> | undefined) {
    ref?.nativeElement.querySelector('[role="textbox"]')?.setAttribute('aria-labelledby', 'email-template-content-label')
  }
  templates: EmailTemplate[]
  selectedTemplate: EmailTemplate
  selectedTemplateForm = new FormGroup({
    selectedTemplate: new FormControl<number | null>(null),
  })
  templateForm = new FormGroup({
    subject: new FormControl('', [Validators.required]),
    html_content: new FormControl('', [Validators.required]),
  })

  // The example's translations escape the braces (\{\{latitude\}\}) so they aren't treated as placeholders; show them plainly
  unescapeBraces(text: string): string {
    return text.replace(/\\([{}])/g, '$1')
  }

  ngOnInit(): void {
    this._userService.currentOrganizationId$
      .pipe(
        takeUntil(this._unsubscribeAll$),
        tap((orgId) => {
          this._orgId = orgId
        }),
        switchMap(() => this._postOfficeService.emailTemplates$),
        map((templates) => templates.sort((a, b) => naturalSort(a.name, b.name))),
        tap((templates) => {
          this.templates = templates
          this.selectedTemplate = this.templates[0]
          this.setForm()
        }),
      )
      .subscribe()
  }

  setForm() {
    if (this.selectedTemplate) {
      this.selectedTemplateForm.get('selectedTemplate').setValue(this.selectedTemplate.id)
      this.selectTemplate()
    } else {
      this.selectedTemplateForm.reset()
      this.templateForm.reset({}, { emitEvent: false })
    }
  }

  ngOnDestroy(): void {
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }

  toggleHelp = () => {
    this.helpOpened = !this.helpOpened
  }

  selectTemplate() {
    this.selectedTemplate = this.templates.find((t) => t.id === this.selectedTemplateForm.get('selectedTemplate').value)
    this.templateForm.get('subject').patchValue(this.selectedTemplate.subject)
    this.templateForm.get('html_content').patchValue(sanitizeEmailHtml(this.selectedTemplate.html_content))
  }

  refreshTemplates(selectedId: number | null): void {
    this._postOfficeService.getEmailTemplates(this._orgId).subscribe(() => {
      if (selectedId) {
        this.selectedTemplateForm.get('selectedTemplate').setValue(selectedId)
        this.selectTemplate()
      } else {
        this.selectedTemplateForm.get('selectedTemplate').setValue(this.templates[0].id)
        this.selectTemplate()
      }
    })
  }

  rename() {
    const dialogRef = this._dialog.open(FormModalComponent, {
      width: MODAL_WIDTH.md,
      data: { template: this.selectedTemplate, organization_id: this._orgId },
    })

    dialogRef
      .afterClosed()
      .pipe(
        takeUntil(this._unsubscribeAll$),
        tap(() => {
          this.refreshTemplates(this.selectedTemplate.id)
        }),
      )
      .subscribe()
  }

  create() {
    const dialogRef = this._dialog.open(FormModalComponent, {
      width: MODAL_WIDTH.md,
      data: { organization_id: this._orgId },
    })

    dialogRef
      .afterClosed()
      .pipe(
        takeUntil(this._unsubscribeAll$),
        tap((newId: number) => {
          this.refreshTemplates(newId)
        }),
      )
      .subscribe()
  }

  delete() {
    const dialogRef = this._dialog.open(DeleteModalComponent, {
      width: MODAL_WIDTH.md,
      data: { model: this._transloco.translate('Email Template'), instance: this.selectedTemplate.name },
    })

    dialogRef
      .afterClosed()
      .pipe(
        takeUntil(this._unsubscribeAll$),
        filter(Boolean),
        switchMap(() => this._postOfficeService.delete(this.selectedTemplate.id, this._orgId)),
        tap(() => {
          this.refreshTemplates(null)
        }),
      )
      .subscribe()
  }

  save() {
    const html = this.templateForm.get('html_content').value
    const text = new DOMParser().parseFromString(html ?? '', 'text/html').body.textContent
    const target = this.selectedTemplate
    const template = { ...target, subject: this.templateForm.get('subject').value, html_content: html, content: text }
    // the edits stay in the form if the server rejects them (e.g., template tags), so they can be fixed
    this._postOfficeService.update(this._orgId, template).subscribe(() => {
      Object.assign(target, template)
      this.refreshTemplates(this.selectedTemplate.id)
      this._snackBarService.success(this._transloco.translate('Template Updated'))
    })
  }
}
