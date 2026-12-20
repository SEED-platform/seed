// A point of the data, which the API gives as "SRID=4326;POINT (-104.99 39.74)"
const POINT_PATTERN = /POINT\s*\(\s*(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s*\)/i

/**
 * The geometry fields a record can place itself on a map by: its location (`long_lat`, or `latitude` and `longitude`), the
 * bounding box and centroid of its UBID, and its footprint
 */
export type MapGeometryFields = {
  [key: string]: unknown;
  bounding_box?: unknown;
  centroid?: unknown;
  latitude?: unknown;
  long_lat?: unknown;
  longitude?: unknown;
  property_footprint?: unknown;
  taxlot_footprint?: unknown;
}

/**
 * WKT without the "SRID=4326;" the API puts in front of it, which OpenLayers does not read. Anything but text is nothing.
 */
export const stripSrid = (wkt: unknown): string | null => {
  if (typeof wkt !== 'string') return null

  const text = wkt.replace(/^SRID=\d+;/, '').trim()
  return text || null
}

const isCoordinate = ({ longitude, latitude }: { longitude: number; latitude: number }): boolean => {
  return Number.isFinite(longitude) && Number.isFinite(latitude) && Math.abs(longitude) <= 180 && Math.abs(latitude) <= 90
}

/**
 * Where a record is, as [longitude, latitude]: from its `long_lat`, or else its `latitude` and `longitude`. Null when it has
 * neither, or a place that is not on Earth.
 */
export const geometryLocation = (fields: MapGeometryFields): [number, number] | null => {
  const match = POINT_PATTERN.exec(stripSrid(fields.long_lat) ?? '')
  if (match) {
    const [longitude, latitude] = [Number(match[1]), Number(match[2])]
    if (isCoordinate({ longitude, latitude })) return [longitude, latitude]
  }

  const [longitude, latitude] = [Number(fields.longitude), Number(fields.latitude)]
  const given = fields.longitude != null && fields.latitude != null && fields.longitude !== '' && fields.latitude !== ''
  return given && isCoordinate({ longitude, latitude }) ? [longitude, latitude] : null
}

/**
 * Whether there is anything to show of a record on a map
 */
export const hasMapGeometry = (fields: MapGeometryFields | null | undefined): boolean => {
  if (!fields) return false

  return (
    !!geometryLocation(fields)
    || [fields.bounding_box, fields.centroid, fields.property_footprint, fields.taxlot_footprint].some((wkt) => {
      const text = stripSrid(wkt)
      return !!text && !/\bEMPTY\s*$/i.test(text)
    })
  )
}
