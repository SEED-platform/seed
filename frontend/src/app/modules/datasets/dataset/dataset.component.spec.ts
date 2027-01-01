import { TestBed } from '@angular/core/testing'
import { MatDialog } from '@angular/material/dialog'
import { ActivatedRoute, Router } from '@angular/router'
import type { CellClickedEvent } from 'ag-grid-community'
import { BehaviorSubject, of, throwError } from 'rxjs'
import type { Mock } from 'vitest'
import type { Dataset, ImportFile } from '@seed/api'
import { CycleService, DatasetService, MediaService, UserService } from '@seed/api'
import { ConfigService } from '@seed/services'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import { DatasetComponent } from './dataset.component'

describe('DatasetComponent', () => {
  const setup = async (get: Mock, cycles$ = of([{ id: 1, name: '2024' }])) => {
    await TestBed.configureTestingModule({
      imports: [DatasetComponent, getTranslocoTestingModule()],
      providers: [
        { provide: ActivatedRoute, useValue: { snapshot: { params: { id: 2 } } } },
        { provide: ConfigService, useValue: { gridTheme$: of(null) } },
        { provide: CycleService, useValue: { cycles$ } },
        { provide: DatasetService, useValue: { get } },
        { provide: MatDialog, useValue: {} },
        { provide: MediaService, useValue: {} },
        { provide: Router, useValue: {} },
        { provide: UserService, useValue: { currentOrganizationId$: of(1) } },
      ],
    })
      .overrideComponent(DatasetComponent, { set: { template: '', imports: [] } })
      .compileComponents()
    const fixture = TestBed.createComponent(DatasetComponent)
    fixture.detectChanges()
    return fixture
  }

  it('shows an inline error when the dataset fails to load, and clears it on a successful retry', async () => {
    const dataset = { id: 2, name: 'Dataset', importfiles: [] } as Dataset
    const get = vi
      .fn()
      .mockName('get')
      .mockReturnValueOnce(throwError(() => new Error('500')))
      .mockReturnValueOnce(of(dataset))
    const fixture = await setup(get)
    const component = fixture.componentInstance

    expect(component.loading).toBe(false)
    expect(component.loadError).toBe(true)

    component.loadDataset()

    expect(component.loadError).toBe(false)
    expect(component.loading).toBe(false)
    expect(component.importFiles).toEqual([])
    fixture.destroy()
  })

  it('clears the inline error when a later cycle emission successfully reloads the dataset', async () => {
    const cycles$ = new BehaviorSubject([{ id: 1, name: '2024' }])
    const dataset = { id: 2, name: 'Dataset', importfiles: [] } as Dataset
    const get = vi
      .fn()
      .mockName('get')
      .mockReturnValueOnce(throwError(() => new Error('500')))
      .mockReturnValueOnce(of(dataset))
    const fixture = await setup(get, cycles$)
    const component = fixture.componentInstance

    expect(component.loadError).toBe(true)
    cycles$.next([{ id: 2, name: '2025' }])

    expect(component.loadError).toBe(false)
    expect(component.dataset).toEqual(dataset)
    fixture.destroy()
  })

  it('keeps the files already shown when a later refresh fails', async () => {
    const importFile = { id: 8, cycle: 1, uploaded_filename: 'data.csv' } as ImportFile
    const dataset = { id: 2, name: 'Dataset', importfiles: [importFile] } as Dataset
    const get = vi
      .fn()
      .mockName('get')
      .mockReturnValueOnce(of(dataset))
      .mockReturnValueOnce(throwError(() => new Error('500')))
    const fixture = await setup(get)
    const component = fixture.componentInstance

    component.getDataset().subscribe()

    expect(component.loadError).toBe(false)
    expect(component.importFiles.length).toBe(1)
    fixture.destroy()
  })

  it('downloads import files with the media service', async () => {
    const download = vi.fn().mockName('download').mockReturnValue(of(undefined))
    const importFile = { id: 8, cycle: 1, file: '/seed/media/uploads/data_ab12.csv', uploaded_filename: 'data.csv' } as ImportFile
    const dataset = { id: 2, name: 'Dataset', importfiles: [importFile] } as Dataset
    await TestBed.configureTestingModule({
      imports: [DatasetComponent, getTranslocoTestingModule()],
      providers: [
        { provide: ActivatedRoute, useValue: { snapshot: { params: { id: 2 } } } },
        { provide: ConfigService, useValue: { gridTheme$: of(null) } },
        { provide: CycleService, useValue: { cycles$: of([{ id: 1, name: '2024' }]) } },
        { provide: DatasetService, useValue: { get: () => of(dataset) } },
        { provide: MatDialog, useValue: {} },
        { provide: MediaService, useValue: { download } },
        { provide: Router, useValue: {} },
        { provide: UserService, useValue: { currentOrganizationId$: of(1) } },
      ],
    })
      .overrideComponent(DatasetComponent, { set: { template: '', imports: [] } })
      .compileComponents()
    const fixture = TestBed.createComponent(DatasetComponent)
    fixture.detectChanges()

    const target = document.createElement('span')
    target.setAttribute('data-action', 'download')
    fixture.componentInstance.onCellClicked({
      colDef: { field: 'rowActions' },
      data: { id: 8 },
      event: { target },
    } as unknown as CellClickedEvent)

    expect(download).toHaveBeenCalledExactlyOnceWith('/seed/media/uploads/data_ab12.csv', 'data.csv')
    fixture.destroy()
  })

  it("shows a file's download and delete buttons beside its mapping and pairing buttons", async () => {
    const dataset = { id: 2, name: 'Dataset', importfiles: [{ id: 8, cycle: 1 }] } as Dataset
    const fixture = await setup(vi.fn().mockReturnValue(of(dataset)))
    const component = fixture.componentInstance

    expect(component.columnDefs.slice(-2).map(({ field }) => field)).toEqual(['actions', 'rowActions'])
    expect(component.getActions().map(({ action }) => action)).toEqual(['download', 'delete'])
    fixture.destroy()
  })
})
