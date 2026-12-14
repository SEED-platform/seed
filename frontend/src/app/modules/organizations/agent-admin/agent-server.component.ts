import { DecimalPipe } from '@angular/common'
import type { OnDestroy, OnInit } from '@angular/core'
import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core'
import { TranslocoDirective, TranslocoService } from '@jsverse/transloco'
import { catchError, EMPTY, filter, finalize, Subject, switchMap, take, takeUntil, tap } from 'rxjs'
import type { AgentAdminConfig, AgentConnectionStep, AgentReadMode } from '@seed/api'
import { AgentService } from '@seed/api'
import { MaterialImports } from '@seed/materials'
import { ConfirmationService } from '@seed/services'

// The labels are keys, which the template translates
const STEP_LABELS: Record<AgentConnectionStep['step'], string> = {
  configuration: 'Configuration',
  models: 'Models',
  embedding: 'Embedding',
  chat: 'Chat',
}

/**
 * For superusers: the server's agent settings, which are environment variables shown here and changed only there, a test
 * of the model server, and reading every organization's files.
 */
@Component({
  selector: 'seed-agent-server',
  templateUrl: './agent-server.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  imports: [DecimalPipe, MaterialImports, TranslocoDirective],
})
export class AgentServerComponent implements OnDestroy, OnInit {
  private _agentService = inject(AgentService)
  private _confirmationService = inject(ConfirmationService)
  private _transloco = inject(TranslocoService)
  private readonly _unsubscribeAll$ = new Subject<void>()

  config = signal<AgentAdminConfig | null>(null)
  failed = signal(false)
  steps = signal<AgentConnectionStep[] | null>(null)
  testing = signal(false)
  reading = signal(false)

  ngOnInit() {
    this.load()
  }

  load() {
    this.failed.set(false)
    this._agentService
      .getAdminConfig()
      .pipe(
        take(1),
        takeUntil(this._unsubscribeAll$),
        tap((config) => {
          this.config.set(config)
        }),
        // Already reported by the service
        catchError(() => {
          this.failed.set(true)
          return EMPTY
        }),
      )
      .subscribe()
  }

  test() {
    this.testing.set(true)
    this.steps.set(null)
    this._agentService
      .testConnection()
      .pipe(
        take(1),
        takeUntil(this._unsubscribeAll$),
        finalize(() => {
          this.testing.set(false)
        }),
        catchError(() => EMPTY),
      )
      .subscribe((steps) => {
        this.steps.set(steps)
      })
  }

  // Everything again asks first: it spends embedding tokens on every file of every organization
  read(mode: AgentReadMode) {
    const confirmed$ =
      mode === 'pending'
        ? this._agentService.adminRead({ mode })
        : this._confirmationService
            .open({
              title: this._transloco.translate('Read again'),
              message: this._transloco.translate(
                "Read every organization's documents and reference files again? This spends embedding tokens on each one.",
              ),
              actions: {
                confirm: { label: this._transloco.translate('Read again'), color: 'primary' },
                cancel: { show: true, label: this._transloco.translate('Cancel') },
              },
            })
            .afterClosed()
            .pipe(
              take(1),
              filter((result) => result === 'confirmed'),
              switchMap(() => this._agentService.adminRead({ mode })),
            )

    this.reading.set(true)
    confirmed$
      .pipe(
        takeUntil(this._unsubscribeAll$),
        finalize(() => {
          this.reading.set(false)
        }),
        catchError(() => EMPTY),
      )
      .subscribe(() => {
        this.load()
      })
  }

  stepLabel(step: AgentConnectionStep['step']): string {
    return STEP_LABELS[step] ?? step
  }

  // Shown as text: booleans as yes or no, and nothing as a dash
  settingValue(value: AgentAdminConfig['settings'][number]['value']): string {
    if (value === true) return this._transloco.translate('Yes')
    if (value === false) return this._transloco.translate('No')
    return value === null || value === '' ? '—' : String(value)
  }

  ngOnDestroy() {
    this._unsubscribeAll$.next()
    this._unsubscribeAll$.complete()
  }
}
