import type { Coordinate } from 'ol/coordinate'
import WKT from 'ol/format/WKT'
import MultiPolygon from 'ol/geom/MultiPolygon'
import Polygon from 'ol/geom/Polygon'

// The picture of a footprint: its outline as the path of an SVG of this width and height
export type FootprintShape = {
  width: number;
  height: number;
  path: string;
}

// The longer side of the picture, in pixels
const SIZE = 180
// Room for the stroke, which would be clipped at the edge of the picture
const PADDING = 2

const wkt = new WKT()

// The rings of the polygons of a footprint, in Web Mercator so that the shape looks as it does on a map at any latitude
const ringsOf = (text: string): Coordinate[][] => {
  try {
    const geometry = wkt.readGeometry(text.replace(/^SRID=\d+;/i, ''), { dataProjection: 'EPSG:4326', featureProjection: 'EPSG:3857' })
    if (geometry instanceof Polygon) return geometry.getCoordinates()
    if (geometry instanceof MultiPolygon) return geometry.getCoordinates().flat()
  } catch {
    // Not a footprint that can be drawn: the caller shows the text
  }
  return []
}

/**
 * The outline of the polygon (or polygons) of a footprint, as the path of a picture that fits in a square of SIZE pixels,
 * or null when the text is not a footprint that can be drawn. A polygon's holes are left empty.
 */
export const footprintShape = (text: string): FootprintShape | null => {
  const rings = ringsOf(text)
  const points = rings.flat()
  if (!points.length) return null

  let [minX, minY, maxX, maxY] = [Infinity, Infinity, -Infinity, -Infinity]
  for (const [x, y] of points) {
    minX = Math.min(minX, x)
    maxX = Math.max(maxX, x)
    minY = Math.min(minY, y)
    maxY = Math.max(maxY, y)
  }
  const extent = Math.max(maxX - minX, maxY - minY)
  if (!Number.isFinite(extent) || extent <= 0) return null

  const scale = (SIZE - PADDING) / extent
  const width = Math.ceil((maxX - minX) * scale + PADDING)
  const height = Math.ceil((maxY - minY) * scale + PADDING)
  // North is up: the picture's y runs down
  const point = ([x, y]: Coordinate) =>
    `${((x - minX) * scale + PADDING / 2).toFixed(2)},${(height - ((y - minY) * scale + PADDING / 2)).toFixed(2)}`
  const path = rings.map((ring) => `M${ring.map(point).join('L')}Z`).join('')
  return { width, height, path }
}
