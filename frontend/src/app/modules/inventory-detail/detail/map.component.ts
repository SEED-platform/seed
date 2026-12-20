import type { AfterViewInit, ElementRef, OnChanges, OnDestroy, SimpleChanges } from '@angular/core'
import { ChangeDetectionStrategy, Component, computed, effect, inject, Input, viewChild } from '@angular/core'
import { TranslocoDirective } from '@jsverse/transloco'
import { platformModifierKeyOnly } from 'ol/events/condition'
import Feature from 'ol/Feature'
import WKT from 'ol/format/WKT'
import Point from 'ol/geom/Point'
import { defaults as defaultInteractions, MouseWheelZoom } from 'ol/interaction'
import VectorLayer from 'ol/layer/Vector'
import Map from 'ol/Map'
import { fromLonLat } from 'ol/proj'
import VectorSource from 'ol/source/Vector'
import Circle from 'ol/style/Circle'
import Fill from 'ol/style/Fill'
import Stroke from 'ol/style/Stroke'
import Style from 'ol/style/Style'
import View from 'ol/View'
import { MaterialImports } from '@seed/materials'
import type { BaseMapId } from '@seed/services/map'
import {
  BASE_MAPS,
  createBaseMapLayers,
  geometryLocation,
  MAP_DATA_PROJECTION,
  MAP_DEFAULT_CENTER,
  MAP_DEFAULT_ZOOM,
  MAP_LOCATION_ZOOM,
  MAP_MAX_ZOOM,
  MAP_VIEW_PROJECTION,
  MapService,
  stripSrid,
} from '@seed/services/map'
import type { InventoryType, State } from 'app/modules/inventory/inventory.types'

// What a feature is, which decides how it is drawn: the outline of the building or lot, the bounding box and the centroid of
// its UBID, and where it is
type FeatureKind = 'footprint' | 'boundingBox' | 'centroid' | 'location'

const COLORS = { property: '#185189', taxlot: '#10A0A0', footprint: 'rgb(245 158 11)', footprintFill: 'rgb(245 158 11 / 25%)', halo: '#ffffff' }
// The closest a map zooms to fit an outline, so a small one is not blown up past what the imagery shows
const FIT_MAX_ZOOM = 18
const FIT_PADDING = [24, 24, 24, 24]

/**
 * A small map of one property or tax lot: where it is, its outline and the bounding box and centroid of its UBID when it has
 * them, on a map or satellite imagery the user can switch between, zoom and pan. It fills the element it is in. The default
 * mapping configuration (projections, base maps, zoom) is in `@seed/services/map`.
 */
@Component({
  selector: 'seed-inventory-detail-map',
  templateUrl: './map.component.html',
  changeDetection: ChangeDetectionStrategy.Eager,
  host: { class: 'block h-full w-full' },
  imports: [MaterialImports, TranslocoDirective],
})
export class MapComponent implements AfterViewInit, OnChanges, OnDestroy {
  private _baseLayers = createBaseMapLayers()
  private _mapService = inject(MapService)
  private _source = new VectorSource<Feature>()
  // Where the zoom is going, while a button's animation runs. It is cleared when that animation ends or is interrupted
  private _zoomTarget: number | undefined
  // Counts the buttons' animations, so only the latest one clears the target when it ends
  private _zoomAnimation = 0
  // The styles of the kinds of feature, made when first drawn
  private _styles: Partial<Record<FeatureKind, Style>> = {}
  private readonly _target = viewChild.required<ElementRef<HTMLElement>>('target')

  @Input() state: State
  @Input() type: InventoryType

  readonly baseMap = this._mapService.baseMap
  readonly baseMaps = BASE_MAPS
  readonly attribution = computed(() => BASE_MAPS.find(({ id }) => id === this.baseMap()).attribution)
  map: Map

  constructor() {
    // The map shows the base map the user chose, and keeps the others' tiles for when they choose again
    effect(() => {
      const chosen = this.baseMap()
      for (const [id, layer] of Object.entries(this._baseLayers)) layer.setVisible(id === chosen)
    })
  }

  ngAfterViewInit() {
    this.map = new Map({
      target: this._target().nativeElement,
      layers: [...Object.values(this._baseLayers), new VectorLayer({ source: this._source, style: (feature) => this._style(feature.get('kind') as FeatureKind) })],
      view: new View({ center: fromLonLat(MAP_DEFAULT_CENTER), zoom: MAP_DEFAULT_ZOOM, maxZoom: MAP_MAX_ZOOM }),
      // The controls are the component's own buttons
      controls: [],
      // A page that scrolls would zoom the map instead when the pointer is over it, so the wheel zooms with Ctrl or Command
      interactions: defaultInteractions({ mouseWheelZoom: false, altShiftDragRotate: false, pinchRotate: false }).extend([
        new MouseWheelZoom({ condition: platformModifierKeyOnly }),
      ]),
    })
    this.initMap()
  }

  ngOnChanges(changes: SimpleChanges) {
    if (changes.state && !changes.state.firstChange && this.map) this.initMap()
  }

  ngOnDestroy() {
    this.map?.setTarget(undefined)
  }

  /**
   * Shows the state on the map again and goes back to it: when it changes, and for the button that resets a map the user moved
   */
  initMap() {
    if (!this.map) return

    // The colors are of the type of the record, which a page that shows another record can change
    this._styles = {}
    this._source.clear()
    this._source.addFeatures(this._features())
    this._fitView()
  }

  setBaseMap(id: BaseMapId) {
    this._mapService.baseMap.set(id)
  }

  zoomBy(delta: number) {
    const view = this.map?.getView()
    if (!view) return

    // While a button's animation runs the view is part of the way there, so clicking again goes on from where it is going.
    // Another animation (such as the wheel's) has no target here, so the click goes on from where the view is
    const from = view.getAnimating() ? (this._zoomTarget ?? view.getZoom()) : view.getZoom()
    const target = view.getConstrainedZoom(from + delta)
    const animation = ++this._zoomAnimation
    this._zoomTarget = target
    view.animate({ zoom: target, duration: 150 }, () => {
      if (animation === this._zoomAnimation) this._zoomTarget = undefined
    })
  }

  // Fits the outline (or else the UBID's bounding box), or goes to where the record is and zooms to about a city block
  private _fitView() {
    const view = this.map.getView()
    const shape = this._find('footprint') ?? this._find('boundingBox')
    if (shape) {
      view.fit(shape.getGeometry().getExtent(), { size: this.map.getSize(), padding: FIT_PADDING, maxZoom: FIT_MAX_ZOOM })
      return
    }

    const place = this._find('location') ?? this._find('centroid')
    if (place) {
      const extent = place.getGeometry().getExtent()
      view.setCenter([(extent[0] + extent[2]) / 2, (extent[1] + extent[3]) / 2])
      view.setZoom(MAP_LOCATION_ZOOM)
    }
  }

  private _find(kind: FeatureKind): Feature | undefined {
    return this._source.getFeatures().find((feature) => feature.get('kind') === kind)
  }

  private _features(): Feature[] {
    const [state, format] = [this.state, new WKT()]
    const features: Feature[] = []
    const read = (kind: FeatureKind, wkt: unknown) => {
      const text = stripSrid(wkt)
      if (!text) return

      try {
        const feature = format.readFeature(text, { dataProjection: MAP_DATA_PROJECTION, featureProjection: MAP_VIEW_PROJECTION })
        if (!feature.getGeometry()?.getExtent().every(Number.isFinite)) return
        feature.set('kind', kind)
        features.push(feature)
      } catch {
        // A geometry that cannot be read is left off the map, as there may be others
      }
    }

    read('footprint', this.type === 'taxlots' ? state.taxlot_footprint : state.property_footprint)
    read('boundingBox', state.bounding_box)
    read('centroid', state.centroid)
    const location = geometryLocation(state)
    if (location) {
      const feature = new Feature(new Point(fromLonLat(location)))
      feature.set('kind', 'location')
      features.push(feature)
    }
    return features
  }

  private _style(kind: FeatureKind): Style {
    this._styles[kind] ??= this._createStyle(kind)
    return this._styles[kind]
  }

  private _createStyle(kind: FeatureKind): Style {
    const color = this.type === 'taxlots' ? COLORS.taxlot : COLORS.property
    switch (kind) {
      case 'footprint':
        return new Style({ stroke: new Stroke({ color: COLORS.footprint, width: 2 }), fill: new Fill({ color: COLORS.footprintFill }) })
      case 'location':
        return new Style({ image: new Circle({ radius: 7, fill: new Fill({ color }), stroke: new Stroke({ color: COLORS.halo, width: 2 }) }) })
      default:
        return new Style({ stroke: new Stroke({ color, width: 2 }) })
    }
  }
}
