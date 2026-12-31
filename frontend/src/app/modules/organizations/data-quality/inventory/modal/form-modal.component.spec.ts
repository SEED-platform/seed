import { TestBed } from '@angular/core/testing'
import { provideNativeDateAdapter } from '@angular/material/core'
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog'
import { of } from 'rxjs'
import type { Column, Rule } from '@seed/api'
import { DataQualityService, LabelService } from '@seed/api'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { FormModalComponent } from './form-modal.component'

const column = (overrides: Partial<Column>): Column => ({ derived_column: null, table_name: 'PropertyState', ...overrides }) as Column

describe('FormModalComponent (data quality inventory rule)', () => {
  const setup = async (rule: Rule | null = null, { render = false } = {}) => {
    const postRule = vi.fn().mockName('postRule').mockReturnValue(of({}))
    const putRule = vi.fn().mockName('putRule').mockReturnValue(of({}))
    const columns = [
      column({ column_name: 'site_eui', display_name: 'Site EUI' }),
      column({ column_name: 'EUI Target Dif', display_name: 'EUI Target Dif', derived_column: 7 }),
      column({ column_name: 'jurisdiction_tax_lot_id', display_name: 'Tax Lot ID', table_name: 'TaxLotState' }),
    ]
    TestBed.configureTestingModule({
      imports: [FormModalComponent, getTranslocoTestingModule()],
      providers: [
        provideNativeDateAdapter(),
        {
          provide: MAT_DIALOG_DATA,
          useValue: { rule, orgId: 1, columns$: of(columns), tableName: 'PropertyState', currentRules: [] },
        },
        { provide: MatDialogRef, useValue: { afterOpened: () => of(undefined), close: vi.fn().mockName('close') } },
        { provide: DataQualityService, useValue: { postRule, putRule } },
        { provide: LabelService, useValue: { labels$: of([]) } },
      ],
    })
    if (!render) TestBed.overrideComponent(FormModalComponent, { set: { template: '', imports: [] } })
    await TestBed.compileComponents()

    const fixture = TestBed.createComponent(FormModalComponent)
    fixture.detectChanges()
    await fixture.whenStable()
    return { component: fixture.componentInstance, fixture, postRule, putRule }
  }

  it('only offers columns from the rule table', async () => {
    const { component } = await setup()
    expect(component.columns.map((c) => c.column_name)).toEqual(['site_eui', 'EUI Target Dif'])
  })

  it('flags rules on derived columns so the backend evaluates the formula', async () => {
    const { component, postRule } = await setup()
    component.form.patchValue({ field: 'EUI Target Dif', condition: 'range', data_type: 0, max: 0, severity: 2, status_label: 3 })
    component.onSubmit()
    const { rule } = vi.mocked(postRule).mock.lastCall[0] as { rule: Rule }
    expect(rule.for_derived_column).toBe(true)
  })

  it('clears the flag when an existing derived rule is moved to a regular column', async () => {
    const existing = { id: 9, field: 'EUI Target Dif', for_derived_column: true, condition: 'range', table_name: 'PropertyState' } as Rule
    const { component, putRule } = await setup(existing)
    component.form.patchValue({ field: 'site_eui' })
    component.onSubmit()
    const { rule } = vi.mocked(putRule).mock.lastCall[0] as { rule: Rule }
    expect(rule.for_derived_column).toBe(false)
  })

  it("edits a date rule's limits as dates, and saves them as the numbers the API uses", async () => {
    const existing = { id: 9, field: 'site_eui', condition: 'range', data_type: 2, min: 18890101, max: 20261231, severity: 0 } as Rule
    const { component, fixture, putRule } = await setup(existing, { render: true })
    const inputs = [...(fixture.nativeElement as HTMLElement).querySelectorAll<HTMLInputElement>('.mat-datepicker-input')]
    expect(inputs.map(({ value }) => value)).toEqual(['1/1/1889', '12/31/2026'])
    expect(component.form.valid).toBe(true)

    for (const [i, value] of ['2/29/2020', ''].entries()) {
      inputs[i].value = value
      inputs[i].dispatchEvent(new Event('input'))
    }
    component.onSubmit()
    const { rule } = vi.mocked(putRule).mock.lastCall[0] as { rule: Rule }
    expect(rule).toMatchObject({ min: 20200229, max: null })
  })

  it('clears the limits when switching between dates and numbers', async () => {
    const { component, postRule } = await setup()
    component.form.patchValue({ field: 'site_eui', condition: 'range', severity: 0, data_type: 0, min: 5 })
    component.form.patchValue({ data_type: 5 })
    expect(component.form.value.min).toBe(5)
    component.form.patchValue({ data_type: 2 })
    expect(component.form.value.min).toBeNull()

    component.form.patchValue({ min: new Date(2026, 11, 31), max: new Date(2020, 0, 1) })
    expect(component.formErrors).toEqual(['Min must be before max'])
    component.form.patchValue({ data_type: 0, max: 7 })
    component.onSubmit()
    const { rule } = vi.mocked(postRule).mock.lastCall[0] as { rule: Rule }
    expect(rule).toMatchObject({ min: null, max: 7 })
  })
})
