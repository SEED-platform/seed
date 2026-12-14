import { downloadBlob } from './download-blob'

describe('downloadBlob', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('saves the blob with the file name and revokes its URL after the click', () => {
    const anchor = document.createElement('a')
    vi.spyOn(anchor, 'click').mockReturnValue(undefined)
    vi.spyOn(document, 'createElement').mockReturnValue(anchor)
    const blob = new Blob(['data'])
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:test')
    const revokeObjectURL = vi.spyOn(URL, 'revokeObjectURL').mockReturnValue(undefined)

    downloadBlob(blob, 'data.csv')

    expect(URL.createObjectURL).toHaveBeenCalledWith(blob)
    expect(anchor.href).toBe('blob:test')
    expect(anchor.download).toBe('data.csv')
    expect(anchor.click).toHaveBeenCalled()
    expect(revokeObjectURL).not.toHaveBeenCalled()

    vi.advanceTimersByTime(0)
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:test')
  })
})
