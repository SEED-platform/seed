import { crc32, createZip } from './zip'

const bytes = (text: string) => new TextEncoder().encode(text)

// Reads the zip back the way an extractor does: by its directory at the end
const readZip = async (blob: Blob) => {
  const data = new Uint8Array(await blob.arrayBuffer())
  const view = new DataView(data.buffer)
  const count = view.getUint16(data.length - 22 + 10, true)
  let position = view.getUint32(data.length - 22 + 16, true)
  const files: { name: string; content: Uint8Array; crc: number }[] = []
  for (let index = 0; index < count; index++) {
    const [crc, size, nameLength, offset] = [view.getUint32(position + 16, true), view.getUint32(position + 24, true), view.getUint16(position + 28, true), view.getUint32(position + 42, true)]
    const name = new TextDecoder().decode(data.slice(position + 46, position + 46 + nameLength))
    const start = offset + 30 + view.getUint16(offset + 26, true)
    files.push({ name, content: data.slice(start, start + size), crc })
    position += 46 + nameLength
  }
  return { signature: view.getUint32(data.length - 22, true), files }
}

describe('crc32', () => {
  it('is the checksum zip files use', () => {
    expect(crc32(bytes('123456789'))).toBe(0xcbf43926)
    expect(crc32(new Uint8Array())).toBe(0)
  })
})

describe('createZip', () => {
  it('stores each entry under its name, with its checksum', async () => {
    const zip = createZip({
      entries: [
        { name: 'site-eui-by-cycle.png', data: bytes('first') },
        { name: 'gross-floor-area-by-cycle.png', data: new Uint8Array([0, 255, 128]) },
      ],
    })

    expect(zip.type).toBe('application/zip')
    const { signature, files } = await readZip(zip)
    expect(signature).toBe(0x06054b50)
    expect(files.map(({ name }) => name)).toEqual(['site-eui-by-cycle.png', 'gross-floor-area-by-cycle.png'])
    expect([...files[0].content]).toEqual([...bytes('first')])
    expect([...files[1].content]).toEqual([0, 255, 128])
    expect(files[0].crc).toBe(crc32(bytes('first')))
  })

  it('makes an empty zip of no entries', async () => {
    const { signature, files } = await readZip(createZip({ entries: [] }))

    expect(signature).toBe(0x06054b50)
    expect(files).toEqual([])
  })
})
