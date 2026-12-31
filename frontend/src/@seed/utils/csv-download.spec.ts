import type { Mock } from 'vitest'
import { csvDownload, csvDownloadRows, neutralizeCsvFormula } from './csv-download'

describe('csvDownload', () => {
  let anchor: HTMLAnchorElement
  let createObjectURL: Mock

  beforeEach(() => {
    // Keeps downloadBlob's deferred revoke from running after the spies are gone
    vi.useFakeTimers()
    anchor = document.createElement('a')
    vi.spyOn(anchor, 'click').mockReturnValue(undefined)
    vi.spyOn(document, 'createElement').mockReturnValue(anchor)
    createObjectURL = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:test')
    vi.spyOn(URL, 'revokeObjectURL').mockReturnValue(undefined)
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('quotes every field and escapes quotes, commas, and newlines', async () => {
    csvDownload('meters', [
      { cycle: '2024 "Annual", v2', note: 'line 1\nline 2', count: 3, missing: null },
      { cycle: 'C:\\path', note: undefined, count: 0, missing: { id: 1 } },
    ])

    expect(anchor.download).toBe('meters.csv')
    expect(anchor.click).toHaveBeenCalled()
    const [blob] = vi.mocked(createObjectURL).mock.lastCall as [Blob]
    expect(await blob.text()).toBe(
      ['"cycle","note","count","missing"', '"2024 ""Annual"", v2","line 1\nline 2","3",""', '"C:\\path","","0","{""id"":1}"'].join('\n'),
    )
  })

  it('does nothing for an empty collection', () => {
    csvDownload('meters', [])

    expect(createObjectURL).not.toHaveBeenCalled()
    expect(anchor.click).not.toHaveBeenCalled()
  })

  it('saves rows of fields, even when two columns share a name', async () => {
    csvDownloadRows({
      title: 'by-region',
      rows: [
        ['Region', 'Office', 'Office'],
        ['North', 1, 2],
      ],
    })

    expect(anchor.download).toBe('by-region.csv')
    const [blob] = vi.mocked(createObjectURL).mock.lastCall as [Blob]
    expect(await blob.text()).toBe('"Region","Office","Office"\n"North","1","2"')
  })
})

describe('neutralizeCsvFormula', () => {
  it('keeps text a spreadsheet would run as a formula from running', () => {
    expect(neutralizeCsvFormula('=HYPERLINK("http://example.com")')).toBe('\'=HYPERLINK("http://example.com")')
    expect(neutralizeCsvFormula('@SUM(A1)')).toBe('\'@SUM(A1)')
    expect(neutralizeCsvFormula('+1-2')).toBe('\'+1-2')
  })

  it('leaves other text and plain numbers as they are', () => {
    expect(neutralizeCsvFormula('Office')).toBe('Office')
    expect(neutralizeCsvFormula('-5')).toBe('-5')
    expect(neutralizeCsvFormula('-1,234.5%')).toBe('-1,234.5%')
    expect(neutralizeCsvFormula('')).toBe('')
  })
})
