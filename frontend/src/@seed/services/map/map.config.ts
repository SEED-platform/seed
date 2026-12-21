import TileLayer from 'ol/layer/Tile'
import OSM from 'ol/source/OSM'
import XYZ from 'ol/source/XYZ'

/**
 * The default mapping configuration. SEED maps use OpenLayers (`ol`), which is already a dependency: do not add another
 * mapping package. Data is in lon/lat (EPSG:4326), and a map's view is in Web Mercator (EPSG:3857), so geometry is read
 * with `dataProjection: MAP_DATA_PROJECTION` and `featureProjection: MAP_VIEW_PROJECTION`, and a point is placed with
 * `fromLonLat`. See "Maps" in the Angular guide (frontend/AGENTS.md).
 */
export const MAP_DATA_PROJECTION = 'EPSG:4326'
export const MAP_VIEW_PROJECTION = 'EPSG:3857'

// With nothing to show, the middle of the US: longitude, latitude (as `fromLonLat` takes them), and the zoom that shows the country
export const MAP_DEFAULT_CENTER: [number, number] = [-99.066067, 39.390897]
export const MAP_DEFAULT_ZOOM = 4.5

// One place with no outline, about a city block across, and the closest the imagery goes (`MAP_MAX_ZOOM` is also the most a map zooms)
export const MAP_LOCATION_ZOOM = 17
export const MAP_MAX_ZOOM = 19

// Satellite imagery tiles: Esri World Imagery, which has no key and covers the world. Its host must stay in the img-src of
// docker/nginx/seed-csp.conf, as the OpenStreetMap hosts are
export const SATELLITE_TILE_URL = 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}'

export type BaseMapId = 'map' | 'satellite'

export type BaseMap = {
  id: BaseMapId;
  // The name for the user, passed as an English translation key
  label: string;
  // Who the tiles are from, which the terms of the tile service require to be shown on the map
  attribution: { text: string; url: string };
}

// The base maps a user can choose between, the default first
export const BASE_MAPS: BaseMap[] = [
  { id: 'map', label: 'Map', attribution: { text: '© OpenStreetMap contributors', url: 'https://www.openstreetmap.org/copyright' } },
  { id: 'satellite', label: 'Satellite', attribution: { text: '© Esri, Maxar, Earthstar Geographics', url: 'https://www.esri.com/' } },
]

/**
 * A layer for each base map, none of them showing: the map shows the one the user chose, by `setVisible`, so that choosing
 * another does not load tiles again
 */
export const createBaseMapLayers = (): Record<BaseMapId, TileLayer> => ({
  map: new TileLayer({ source: new OSM(), visible: false }),
  satellite: new TileLayer({ source: new XYZ({ url: SATELLITE_TILE_URL, maxZoom: MAP_MAX_ZOOM }), visible: false }),
})
