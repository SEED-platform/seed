import { geometryLocation, hasMapGeometry, stripSrid } from './map-location'

describe('stripSrid', () => {
  it('takes the SRID off the WKT the API gives', () => {
    expect(stripSrid('SRID=4326;POINT (-104.99 39.74)')).toBe('POINT (-104.99 39.74)')
    expect(stripSrid('POLYGON ((0 0, 1 0, 1 1, 0 0))')).toBe('POLYGON ((0 0, 1 0, 1 1, 0 0))')
  })

  it('is nothing for what is not text, or is blank', () => {
    expect(stripSrid(null)).toBeNull()
    expect(stripSrid(undefined)).toBeNull()
    expect(stripSrid(12)).toBeNull()
    expect(stripSrid('  ')).toBeNull()
  })
})

describe('geometryLocation', () => {
  it('reads long_lat as [longitude, latitude]', () => {
    expect(geometryLocation({ long_lat: 'SRID=4326;POINT (-104.99 39.74)' })).toEqual([-104.99, 39.74])
    expect(geometryLocation({ long_lat: 'POINT(8 -33.5)' })).toEqual([8, -33.5])
  })

  it('falls back on latitude and longitude, which can be text', () => {
    expect(geometryLocation({ latitude: 39.74, longitude: -104.99 })).toEqual([-104.99, 39.74])
    expect(geometryLocation({ long_lat: null, latitude: '39.74', longitude: '-104.99' })).toEqual([-104.99, 39.74])
  })

  it('prefers long_lat', () => {
    expect(geometryLocation({ long_lat: 'POINT (1 2)', latitude: 3, longitude: 4 })).toEqual([1, 2])
  })

  it('is nothing without a place on Earth', () => {
    expect(geometryLocation({})).toBeNull()
    expect(geometryLocation({ long_lat: 'POINT EMPTY' })).toBeNull()
    expect(geometryLocation({ long_lat: 'POINT (-300 39.74)' })).toBeNull()
    expect(geometryLocation({ latitude: 95, longitude: 10 })).toBeNull()
    expect(geometryLocation({ latitude: null, longitude: null })).toBeNull()
    expect(geometryLocation({ latitude: '', longitude: '' })).toBeNull()
    expect(geometryLocation({ latitude: 39.74 })).toBeNull()
  })
})

describe('hasMapGeometry', () => {
  it('is whether there is a place, an outline, or a UBID to show', () => {
    expect(hasMapGeometry({ long_lat: 'POINT (1 2)' })).toBe(true)
    expect(hasMapGeometry({ latitude: 2, longitude: 1 })).toBe(true)
    expect(hasMapGeometry({ property_footprint: 'SRID=4326;POLYGON ((0 0, 1 0, 1 1, 0 0))' })).toBe(true)
    expect(hasMapGeometry({ taxlot_footprint: 'POLYGON ((0 0, 1 0, 1 1, 0 0))' })).toBe(true)
    expect(hasMapGeometry({ bounding_box: 'POLYGON ((0 0, 1 0, 1 1, 0 0))' })).toBe(true)
    expect(hasMapGeometry({ centroid: 'POINT (1 2)' })).toBe(true)
  })

  it('is false for a record with none', () => {
    expect(hasMapGeometry({ long_lat: null, bounding_box: '', centroid: null })).toBe(false)
    expect(hasMapGeometry({})).toBe(false)
    expect(hasMapGeometry(null)).toBe(false)
    expect(hasMapGeometry(undefined)).toBe(false)
  })
})
