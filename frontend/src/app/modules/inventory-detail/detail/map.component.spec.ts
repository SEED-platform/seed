import type { ComponentFixture } from '@angular/core/testing'
import { TestBed } from '@angular/core/testing'
import { MAT_DIALOG_DATA, MatDialog, MatDialogRef } from '@angular/material/dialog'
import { MatIconTestingModule } from '@angular/material/icon/testing'
import type Feature from 'ol/Feature'
import TileLayer from 'ol/layer/Tile'
import VectorLayer from 'ol/layer/Vector'
import { fromLonLat } from 'ol/proj'
import type VectorSource from 'ol/source/Vector'
import View from 'ol/View'
import { of } from 'rxjs'
import type { MockInstance } from 'vitest'
import { MapService } from '@seed/services/map'
import { getTranslocoTestingModule } from 'app/core/transloco/transloco-testing'
import type { State } from 'app/modules/inventory/inventory.types'
import type { MapDialogData } from './map.component'
import { MapComponent } from './map.component'

const LOCATION = [-104.99, 39.74]
const POLYGON = 'POLYGON ((-104.991 39.739, -104.989 39.739, -104.989 39.741, -104.991 39.741, -104.991 39.739))'
const state = (fields: Record<string, unknown> = {}): State => ({
  id: 1,
  bounding_box: '',
  centroid: '',
  derived_data: {},
  extra_data: {},
  files: [],
  labels: [],
  measures: [],
  scenarios: [],
  long_lat: `SRID=4326;POINT (${LOCATION.join(' ')})`,
  ...fields,
})

describe('MapComponent', () => {
  let fixture: ComponentFixture<MapComponent>
  let component: MapComponent
  let fit: MockInstance<View['fit']>

  const element = () => fixture.nativeElement as HTMLElement
  const button = (label: string) => element().querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`)
  const named = (text: string) => [...element().querySelectorAll('button')].find((item) => item.textContent.trim() === text)
  const features = (): Feature[] => {
    const layer = component.map
      .getLayers()
      .getArray()
      .find((item): item is VectorLayer<VectorSource> => item instanceof VectorLayer)
    return layer.getSource().getFeatures()
  }
  const kinds = () => features().map((feature) => feature.get('kind') as string)
  const baseLayers = () =>
    component.map
      .getLayers()
      .getArray()
      .filter((item): item is TileLayer => item instanceof TileLayer)
  const open = ({ fields = {}, type = 'properties' }: { fields?: Record<string, unknown>; type?: string } = {}) => {
    fixture = TestBed.createComponent(MapComponent)
    component = fixture.componentInstance
    fixture.componentRef.setInput('state', state(fields))
    fixture.componentRef.setInput('type', type)
    fixture.detectChanges()
  }

  beforeEach(async () => {
    // jsdom has no ResizeObserver, which OpenLayers uses to track the size of a map
    vi.stubGlobal(
      'ResizeObserver',
      class {
        observe = vi.fn()
        unobserve = vi.fn()
        disconnect = vi.fn()
      },
    )
    // jsdom has no layout, so there is no size to fit to
    fit = vi.spyOn(View.prototype, 'fit').mockReturnValue(undefined)
    await TestBed.configureTestingModule({ imports: [MapComponent, MatIconTestingModule, getTranslocoTestingModule()] }).compileComponents()
  })

  it('marks where the record is, and goes to it at about a city block', () => {
    open()

    expect(kinds()).toEqual(['location'])
    expect(component.map.getView().getCenter()).toEqual(fromLonLat(LOCATION))
    expect(component.map.getView().getZoom()).toBe(17)
    expect(fit).not.toHaveBeenCalled()
  })

  it('also draws the outline and the UBID, under the marker, and fits the outline', () => {
    open({
      fields: {
        property_footprint: `SRID=4326;${POLYGON}`,
        bounding_box: `SRID=4326;${POLYGON}`,
        centroid: 'SRID=4326;POINT (-104.99 39.74)',
      },
    })

    expect(kinds()).toEqual(['footprint', 'boundingBox', 'centroid', 'location'])
    expect(fit).toHaveBeenCalledOnce()
    const [extent] = fit.mock.lastCall as [number[]]
    expect(extent).toEqual(features()[0].getGeometry().getExtent())
  })

  it('fits the UBID bounding box when there is no outline', () => {
    open({ fields: { bounding_box: POLYGON } })

    expect(fit).toHaveBeenCalledOnce()
    expect((fit.mock.lastCall as [number[]])[0]).toEqual(features()[0].getGeometry().getExtent())
  })

  it('draws the outline of a tax lot, not of a property', () => {
    open({ type: 'taxlots', fields: { taxlot_footprint: POLYGON, property_footprint: 'POLYGON ((0 0, 1 0, 1 1, 0 0))' } })

    const [outline] = features()
    expect(kinds()).toEqual(['footprint', 'location'])
    expect(outline.getGeometry().getExtent()[0]).toBeCloseTo(fromLonLat([-104.991, 39.739])[0])
  })

  it('goes to the centroid of a record with no location or outline', () => {
    open({ fields: { long_lat: null, centroid: 'SRID=4326;POINT (-104.99 39.74)' } })

    expect(kinds()).toEqual(['centroid'])
    expect(component.map.getView().getZoom()).toBe(17)
  })

  it('leaves off a geometry it cannot read, and draws the rest', () => {
    open({ fields: { bounding_box: 'NOT A GEOMETRY', property_footprint: POLYGON } })

    expect(kinds()).toEqual(['footprint', 'location'])
  })

  it('draws the record again when it changes, and goes to it', () => {
    open()

    fixture.componentRef.setInput('state', state({ long_lat: 'SRID=4326;POINT (-71.06 42.36)' }))
    fixture.detectChanges()

    expect(component.map.getView().getCenter()).toEqual(fromLonLat([-71.06, 42.36]))
    expect(kinds()).toEqual(['location'])
  })

  describe('base map', () => {
    it('shows the map until the user chooses the satellite, and then only that', () => {
      open()
      const [map, satellite] = baseLayers()

      expect([map.getVisible(), satellite.getVisible()]).toEqual([true, false])
      expect(named('Map').getAttribute('aria-pressed')).toBe('true')

      named('Satellite').click()
      fixture.detectChanges()

      expect([map.getVisible(), satellite.getVisible()]).toEqual([false, true])
      expect(named('Satellite').getAttribute('aria-pressed')).toBe('true')
      expect(named('Map').getAttribute('aria-pressed')).toBe('false')
    })

    it('says whose the tiles are, as the terms of the tile services ask', () => {
      open()
      expect(element().querySelector('a').textContent).toContain('OpenStreetMap')

      named('Satellite').click()
      fixture.detectChanges()

      const credit = element().querySelector('a')
      expect(credit.textContent).toContain('Esri')
      expect(credit.getAttribute('href')).toBe('https://www.esri.com/')
    })

    it('starts the next map with the base map the user chose', () => {
      open()
      named('Satellite').click()
      fixture.detectChanges()

      open()

      expect(TestBed.inject(MapService).baseMap()).toBe('satellite')
      expect(baseLayers().map((layer) => layer.getVisible())).toEqual([false, true])
    })
  })

  describe('controls', () => {
    // The view is not drawn in jsdom, so what an animation would have done is what is checked, not a frame of it
    it('zooms in and out by one level', () => {
      open()
      const animate = vi.spyOn(component.map.getView(), 'animate').mockReturnValue(undefined)

      button('Zoom in').click()
      button('Zoom out').click()

      expect(animate.mock.calls.map(([options]) => (options as { zoom: number }).zoom)).toEqual([18, 16])
    })

    it('goes on from where an animation is going when a button is clicked again, and not past the closest zoom', () => {
      open()
      const view = component.map.getView()
      const animate = vi.spyOn(view, 'animate').mockReturnValue(undefined)
      vi.spyOn(view, 'getAnimating').mockReturnValue(true)

      button('Zoom in').click()
      button('Zoom in').click()
      button('Zoom in').click()

      // From 17: 18, 19, and 19 again, which is as close as the imagery goes
      expect(animate.mock.calls.map(([options]) => (options as { zoom: number }).zoom)).toEqual([18, 19, 19])
    })

    it('goes back to the record after the user moved the map', () => {
      open()
      component.map.getView().setCenter(fromLonLat([0, 0]))
      component.map.getView().setZoom(5)

      button('Reset map').click()

      expect(component.map.getView().getCenter()).toEqual(fromLonLat(LOCATION))
      expect(component.map.getView().getZoom()).toBe(17)
    })

    it('can be reached with the keyboard: a region with a focusable map and labeled buttons', () => {
      open()

      expect(element().querySelector('section').getAttribute('aria-label')).toBe('Location map')
      expect(element().querySelector('[tabindex="0"]')).not.toBeNull()
      expect(element().querySelector('[role=group]').getAttribute('aria-label')).toBe('Base map')
      for (const label of ['Zoom in', 'Zoom out', 'Reset map', 'Expand map']) expect(button(label)).not.toBeNull()
    })

    it('faces north again when reset', () => {
      open()
      component.map.getView().setRotation(1)

      button('Reset map').click()

      expect(component.map.getView().getRotation()).toBe(0)
    })
  })

  describe('expanded', () => {
    const MOVED = { center: fromLonLat([-71.06, 42.36]), zoom: 12, rotation: 0.5 }

    it('opens the record in a large dialog where the map was, and goes to where it was left when the dialog closes', () => {
      open()
      let opened: MapDialogData
      let startedAt: MapDialogData['view']
      const afterClosed = vi.fn(() => {
        opened.view = MOVED
        return of(undefined)
      })
      const openDialog = vi.spyOn(MatDialog.prototype, 'open').mockImplementation((_component, config) => {
        opened = config.data as MapDialogData
        startedAt = { ...opened.view }
        return { afterClosed } as unknown as MatDialogRef<unknown>
      })

      button('Expand map').click()

      const [component_, config] = openDialog.mock.lastCall
      expect(component_).toBe(MapComponent)
      expect(opened.state).toBe(component.state)
      expect(startedAt).toEqual({ center: fromLonLat(LOCATION), zoom: 17, rotation: 0 })
      expect(config.height).toBe('90vh')
      expect(component.map.getView().getCenter()).toEqual(MOVED.center)
      expect(component.map.getView().getZoom()).toBe(12)
      expect(component.map.getView().getRotation()).toBe(0.5)
    })

    it('starts the dialog map where the small one was, and closes with the collapse button', () => {
      const data: MapDialogData = { state: state(), type: 'properties', view: MOVED }
      const close = vi.fn()
      TestBed.overrideProvider(MAT_DIALOG_DATA, { useValue: data })
      TestBed.overrideProvider(MatDialogRef, { useValue: { close } })
      fixture = TestBed.createComponent(MapComponent)
      component = fixture.componentInstance
      fixture.detectChanges()

      expect(component.expanded).toBe(true)
      expect(kinds()).toEqual(['location'])
      expect(component.map.getView().getCenter()).toEqual(MOVED.center)
      expect(component.map.getView().getZoom()).toBe(12)
      expect(button('Expand map')).toBeNull()

      button('Collapse map').click()

      expect(close).toHaveBeenCalledOnce()
    })
  })
})
