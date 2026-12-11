import type { TranslocoService } from '@jsverse/transloco'
import { firstValueFrom, of, throwError } from 'rxjs'
import type { Column, ColumnService, ProgressResponse } from '@seed/api'
import type { UploaderService } from '@seed/services/uploader/uploader.service'
import type { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { saveColumnChanges } from './column-update'

describe('saveColumnChanges', () => {
  const setup = ({ request = 'ok', status = 'success' }: { request?: 'ok' | 'rejected'; status?: string } = {}) => {
    const columnService = jasmine.createSpyObj<ColumnService>('ColumnService', ['updateMultipleColumns', 'getPropertyColumns', 'getTaxLotColumns'])
    columnService.updateMultipleColumns.and.returnValue(
      request === 'ok' ? of({ progress_key: 'key' } as ProgressResponse) : throwError(() => new Error('400')),
    )
    columnService.getPropertyColumns.and.returnValue(of([] as Column[]))
    columnService.getTaxLotColumns.and.returnValue(of([] as Column[]))
    const uploaderService = jasmine.createSpyObj<UploaderService>('UploaderService', ['checkProgressLoop'])
    uploaderService.checkProgressLoop.and.returnValue(of({ status: 'parsing' }, { status }) as never)
    const snackBar = jasmine.createSpyObj<SnackBarService>('SnackBarService', ['success', 'alert'])
    const transloco = { translate: (key: string) => key } as TranslocoService

    const save = (tableName = 'PropertyState') =>
      firstValueFrom(
        saveColumnChanges({ columnService, snackBar, transloco, uploaderService, organizationId: 1, tableName, changes: { 5: { merge_protection: 0 } } }),
      )
    return { columnService, snackBar, save }
  }

  it('reports success and reloads the columns', async () => {
    const { columnService, snackBar, save } = setup()
    expect(await save()).toBeTrue()
    expect(snackBar.success).toHaveBeenCalledWith('Columns Updated')
    expect(columnService.getPropertyColumns).toHaveBeenCalledWith(1)
    expect(columnService.getTaxLotColumns).not.toHaveBeenCalled()
  })

  it('reloads tax lot columns for tax lot changes', async () => {
    const { columnService, save } = setup()
    await save('TaxLotState')
    expect(columnService.getTaxLotColumns).toHaveBeenCalledWith(1)
  })

  for (const tableName of ['PropertyState', 'TaxLotState']) {
    it(`preserves a successful ${tableName} update when refreshing fails`, async () => {
      const { columnService, snackBar, save } = setup()
      columnService.getPropertyColumns.and.returnValue(throwError(() => new Error('Refresh failed')))
      columnService.getTaxLotColumns.and.returnValue(throwError(() => new Error('Refresh failed')))
      expect(await save(tableName)).toBeTrue()
      expect(snackBar.success).toHaveBeenCalledWith('Columns Updated')
      expect(snackBar.alert).not.toHaveBeenCalled()
    })
  }

  it('reports a failed update task', async () => {
    const { columnService, snackBar, save } = setup({ status: 'error' })
    expect(await save()).toBeFalse()
    expect(snackBar.alert).toHaveBeenCalledWith('Failed to update columns')
    expect(columnService.getPropertyColumns).not.toHaveBeenCalled()
  })

  it("doesn't report a rejected request again, since the column service did", async () => {
    const { snackBar, save } = setup({ request: 'rejected' })
    expect(await save()).toBeFalse()
    expect(snackBar.alert).not.toHaveBeenCalled()
    expect(snackBar.success).not.toHaveBeenCalled()
  })
})
