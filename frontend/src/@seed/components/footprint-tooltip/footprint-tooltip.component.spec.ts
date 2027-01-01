import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import type { ITooltipParams } from 'ag-grid-community'
import type { FootprintTooltipParams } from './footprint-tooltip.component'
import { FootprintTooltipComponent } from './footprint-tooltip.component'

describe('FootprintTooltipComponent', () => {
  let fixture: ComponentFixture<FootprintTooltipComponent>

  // The tooltip loads OpenLayers when it is first shown. Load it here, where there is more time than `waitFor` allows (1
  // second), since a busy computer can take longer than that
  beforeAll(async () => {
    await import('./footprint')
  })

  const element = () => fixture.nativeElement as HTMLElement

  // Shows the tooltip of a cell, once the footprint has been read
  const show = async (value: string | null) => {
    fixture = TestBed.createComponent(FootprintTooltipComponent)
    fixture.componentInstance.agInit({ value, colDef: { headerName: 'Property Footprint' } } as ITooltipParams<unknown, string>)
    await vi.waitFor(() => {
      expect(fixture.componentInstance.shape()).not.toBeUndefined()
    })
    fixture.detectChanges()
  }

  it('shows the shape of the footprint as a picture named for its column', async () => {
    await show('POLYGON ((10 0, 12 0, 12 1, 10 1, 10 0))')

    const picture = element().querySelector('svg')
    expect(picture.getAttribute('role')).toBe('img')
    expect(picture.getAttribute('aria-label')).toBe('Property Footprint')
    expect(picture.style.width).toBe('180px')
    expect(picture.querySelector('path').getAttribute('d')).toMatch(/^M[\d.,L]+Z$/)
    expect(element().textContent.trim()).toBe('')
  })

  it('names the picture for the label it is given, rather than for the column, when the column is not the footprint', async () => {
    fixture = TestBed.createComponent(FootprintTooltipComponent)
    fixture.componentInstance.agInit({
      value: 'POLYGON ((10 0, 12 0, 12 1, 10 1, 10 0))',
      colDef: { headerName: 'Main' },
      label: 'Property Footprint',
    } as FootprintTooltipParams)
    await vi.waitFor(() => {
      expect(fixture.componentInstance.shape()).not.toBeUndefined()
    })
    fixture.detectChanges()

    expect(element().querySelector('svg').getAttribute('aria-label')).toBe('Property Footprint')
  })

  it('shows the text of a footprint that cannot be drawn, such as the footprints of several properties', async () => {
    await show('POLYGON ((10 0, 11 0, 11 1, 10 0)); POLYGON ((20 0, 21 0, 21 1, 20 0))')

    expect(element().querySelector('svg')).toBeNull()
    expect(element().textContent).toContain('POLYGON ((10 0, 11 0, 11 1, 10 0)); POLYGON ((20 0')
  })

  it('shows nothing until the footprint is read', () => {
    fixture = TestBed.createComponent(FootprintTooltipComponent)
    fixture.componentInstance.agInit({ value: 'POLYGON ((10 0, 11 0, 11 1, 10 0))' } as ITooltipParams<unknown, string>)
    fixture.detectChanges()

    expect(element().querySelector('svg')).toBeNull()
    expect(element().textContent.trim()).toBe('')
  })
})
