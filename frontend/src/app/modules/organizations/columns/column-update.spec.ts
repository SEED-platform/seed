import type { TranslocoService } from '@jsverse/transloco'
import { firstValueFrom, of, throwError } from 'rxjs'
import type { MockedObject } from 'vitest'
import type { Column, ColumnService, ProgressResponse } from '@seed/api'
import type { UploaderService } from '@seed/services/uploader/uploader.service'
import type { SnackBarService } from 'app/core/snack-bar/snack-bar.service'
import { saveColumnChanges } from './column-update'

describe('saveColumnChanges', () => {
  const setup = ({ request = 'ok', status = 'success' }: { request?: 'ok' | 'rejected'; status?: string } = {}) => {
    const columnService = {
      updateMultipleColumns: vi.fn().mockName('ColumnService.updateMultipleColumns'),
      getPropertyColumns: vi.fn().mockName('ColumnService.getPropertyColumns'),
      getTaxLotColumns: vi.fn().mockName('ColumnService.getTaxLotColumns'),
    } as unknown as MockedObject<ColumnService>
    columnService.updateMultipleColumns.mockReturnValue(
      request === 'ok' ? of({ progress_key: 'key' } as ProgressResponse) : throwError(() => new Error('400')),
    )
    columnService.getPropertyColumns.mockReturnValue(of([] as Column[]))
    columnService.getTaxLotColumns.mockReturnValue(of([] as Column[]))
    const uploaderService = {
      checkProgressLoop: vi.fn().mockName('UploaderService.checkProgressLoop'),
    } as unknown as MockedObject<UploaderService>
    uploaderService.checkProgressLoop.mockReturnValue(of({ status: 'parsing' }, { status }) as never)
    const snackBar = {
      success: vi.fn().mockName('SnackBarService.success'),
      alert: vi.fn().mockName('SnackBarService.alert'),
    } as unknown as MockedObject<SnackBarService>
    const transloco = { translate: (key: string) => key } as TranslocoService

    const save = (tableName = 'PropertyState') =>
      firstValueFrom(
        saveColumnChanges({
          columnService,
          snackBar,
          transloco,
          uploaderService,
          organizationId: 1,
          tableName,
          changes: { 5: { merge_protection: 0 } },
        }),
      )
    return { columnService, snackBar, save }
  }

  it('reports success and reloads the columns', async () => {
    const { columnService, snackBar, save } = setup()
    expect(await save()).toBe(true)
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
      columnService.getPropertyColumns.mockReturnValue(throwError(() => new Error('Refresh failed')))
      columnService.getTaxLotColumns.mockReturnValue(throwError(() => new Error('Refresh failed')))
      expect(await save(tableName)).toBe(true)
      expect(snackBar.success).toHaveBeenCalledWith('Columns Updated')
      expect(snackBar.alert).not.toHaveBeenCalled()
    })
  }

  it('reports a failed update task', async () => {
    const { columnService, snackBar, save } = setup({ status: 'error' })
    expect(await save()).toBe(false)
    expect(snackBar.alert).toHaveBeenCalledWith('Failed to update columns')
    expect(columnService.getPropertyColumns).not.toHaveBeenCalled()
  })

  it("doesn't report a rejected request again, since the column service did", async () => {
    const { snackBar, save } = setup({ request: 'rejected' })
    expect(await save()).toBe(false)
    expect(snackBar.alert).not.toHaveBeenCalled()
    expect(snackBar.success).not.toHaveBeenCalled()
  })
})
