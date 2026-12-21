import { footprintShape } from './footprint'

const SQUARE = 'POLYGON ((10 0, 11 0, 11 1, 10 1, 10 0))'

// Every coordinate of a path, as [x, y]
const pointsOf = (path: string): number[][] => [...path.matchAll(/(-?\d+\.\d+),(-?\d+\.\d+)/g)].map(([, x, y]) => [Number(x), Number(y)])

describe('footprintShape', () => {
  it('draws the polygon in a picture whose longer side is the size of the picture', () => {
    const shape = footprintShape(SQUARE)

    expect(shape.width).toBe(180)
    expect(shape.height).toBe(180)
    for (const [x, y] of pointsOf(shape.path)) {
      expect(x).toBeGreaterThanOrEqual(1)
      expect(x).toBeLessThanOrEqual(179)
      expect(y).toBeGreaterThanOrEqual(1)
      expect(y).toBeLessThanOrEqual(179)
    }
  })

  it('puts north at the top of the picture', () => {
    const shape = footprintShape('POLYGON ((0 0, 1 0, 0 1, 0 0))')

    // The first point is the southwest corner, which is at the bottom left
    expect(shape.path.startsWith('M1.00,179.00L')).toBe(true)
    const [, top] = pointsOf(shape.path).sort(([, a], [, b]) => a - b)[0]
    expect(top).toBe(1)
  })

  it('keeps the proportions of the building on the ground, not those of degrees, away from the equator', () => {
    // A degree of longitude is about half as long as a degree of latitude at 60 degrees north
    const shape = footprintShape('POLYGON ((10 60, 11 60, 11 61, 10 61, 10 60))')

    expect(shape.height).toBe(180)
    expect(shape.width).toBeGreaterThan(88)
    expect(shape.width).toBeLessThan(94)
  })

  it('draws every polygon of a multipolygon and the holes of a polygon as paths of their own', () => {
    const holed = footprintShape('POLYGON ((0 0, 4 0, 4 4, 0 4, 0 0), (1 1, 2 1, 2 2, 1 2, 1 1))')
    const several = footprintShape('MULTIPOLYGON (((0 0, 1 0, 1 1, 0 0)), ((3 3, 4 3, 4 4, 3 3)))')

    expect(holed.path.match(/M/g)).toHaveLength(2)
    expect(several.path.match(/M/g)).toHaveLength(2)
    expect(several.path.match(/Z/g)).toHaveLength(2)
  })

  it('reads a footprint that names its coordinate system', () => {
    expect(footprintShape(`SRID=4326;${SQUARE}`)).toEqual(footprintShape(SQUARE))
  })

  it('is nothing for what is not a footprint that can be drawn', () => {
    for (const text of ['', 'not a footprint', 'POINT (1 2)', 'POLYGON ((1 1, 1 1, 1 1, 1 1))', 'POLYGON ((10 0, 11 0']) {
      expect(footprintShape(text), text).toBeNull()
    }
  })
})
