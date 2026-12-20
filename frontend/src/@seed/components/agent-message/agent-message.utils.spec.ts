import type { AgentTableBlock } from './agent-message.utils'
import { agentInlinesText, agentTableRows, createAgentTextParser, parseAgentInlines, parseAgentText } from './agent-message.utils'

describe('agentTableRows', () => {
  const table = (text: string) => parseAgentText(text).find((block): block is AgentTableBlock => block.type === 'table')

  it('has the text of the cells as the answer shows it, the header first', () => {
    const rows = agentTableRows(table('| Measure | Cost |\n| --- | --- |\n| **EEM-1** | $1 [2] |\n| `EEM-2` |'))

    expect(rows).toEqual([
      ['Measure', 'Cost'],
      ['EEM-1', '$1 [2]'],
      ['EEM-2', ''],
    ])
  })

  it('keeps text a spreadsheet would run as a formula from running, as a model can be made to write it', () => {
    const rows = agentTableRows(table('| Measure | Cost |\n| --- | --- |\n| =HYPERLINK("http://example.com") | -5 |'))

    expect(rows[1]).toEqual(['\'=HYPERLINK("http://example.com")', '-5'])
  })

  it('reads the inlines of a cell as text', () => {
    expect(agentInlinesText(parseAgentInlines('The **boiler** is `B-1` [1][2].'))).toBe('The boiler is B-1 [1][2].')
  })
})

describe('parseAgentInlines', () => {
  it('finds bold text, code, and citations, keeping the text between', () => {
    expect(parseAgentInlines('The **boiler** is `B-1` [1].')).toEqual([
      { type: 'text', text: 'The ' },
      { type: 'bold', text: 'boiler' },
      { type: 'text', text: ' is ' },
      { type: 'code', text: 'B-1' },
      { type: 'text', text: ' ' },
      { type: 'citation', n: 1 },
      { type: 'text', text: '.' },
    ])
  })

  it('splits grouped citations', () => {
    expect(parseAgentInlines('Both [1, 3][2]')).toEqual([
      { type: 'text', text: 'Both ' },
      { type: 'citation', n: 1 },
      { type: 'citation', n: 3 },
      { type: 'citation', n: 2 },
    ])
  })

  it('leaves markup that is not finished, e.g., in a streaming answer, as text', () => {
    expect(parseAgentInlines('A **bold')).toEqual([{ type: 'text', text: 'A **bold' }])
    expect(parseAgentInlines('See [1')).toEqual([{ type: 'text', text: 'See [1' }])
  })

  it('keeps HTML as text', () => {
    expect(parseAgentInlines('<img src=x onerror=alert(1)>')).toEqual([{ type: 'text', text: '<img src=x onerror=alert(1)>' }])
  })
})

describe('parseAgentText', () => {
  it('splits paragraphs, keeping the line breaks within them', () => {
    expect(parseAgentText('First\nsecond\n\nThird')).toEqual([
      { type: 'paragraph', inlines: [{ type: 'text', text: 'First\nsecond' }] },
      { type: 'paragraph', inlines: [{ type: 'text', text: 'Third' }] },
    ])
  })

  it('groups bullets and numbered items into lists, across blank lines', () => {
    const blocks = parseAgentText('Systems:\n- Boiler [1]\n* Chiller\n\n1. One\n\n2. Two')

    expect(blocks.map((block) => block.type)).toEqual(['paragraph', 'bullets', 'numbers'])
    expect(blocks[1]).toEqual({
      type: 'bullets',
      items: [
        [
          { type: 'text', text: 'Boiler ' },
          { type: 'citation', n: 1 },
        ],
        [{ type: 'text', text: 'Chiller' }],
      ],
    })
    expect(blocks[2]).toEqual({
      type: 'numbers',
      items: [[{ type: 'text', text: 'One' }], [{ type: 'text', text: 'Two' }]],
    })
  })

  it('starts a new list after a paragraph', () => {
    const blocks = parseAgentText('- a\nBetween\n- b')
    expect(blocks.map((block) => block.type)).toEqual(['bullets', 'paragraph', 'bullets'])
  })

  it('shows headings as bold paragraphs, and a line starting with bold text is not a bullet', () => {
    expect(parseAgentText('## Findings\n**Note** this')).toEqual([
      { type: 'paragraph', inlines: [{ type: 'bold', text: 'Findings' }] },
      {
        type: 'paragraph',
        inlines: [
          { type: 'bold', text: 'Note' },
          { type: 'text', text: ' this' },
        ],
      },
    ])
  })

  it('has no blocks for no text', () => {
    expect(parseAgentText('')).toEqual([])
    expect(parseAgentText('\n\n')).toEqual([])
  })

  it('reads a table, whatever its alignment markers, with a cell under every heading', () => {
    const blocks = parseAgentText('Measures:\n| Measure | Cost |\n| :--- | ---: |\n| **EEM-1** | $1 [2] |\n| EEM-2 |\n\nDone')

    expect(blocks.map((block) => block.type)).toEqual(['paragraph', 'table', 'paragraph'])
    expect(blocks[1]).toEqual({
      type: 'table',
      header: [[{ type: 'text', text: 'Measure' }], [{ type: 'text', text: 'Cost' }]],
      rows: [
        [
          [{ type: 'bold', text: 'EEM-1' }],
          [
            { type: 'text', text: '$1 ' },
            { type: 'citation', n: 2 },
          ],
        ],
        [[{ type: 'text', text: 'EEM-2' }], []],
      ],
    })
  })

  it('shows table lines as text until the table has its separator row, as when the answer is still streaming', () => {
    expect(parseAgentText('| Measure | Cost |').map((block) => block.type)).toEqual(['paragraph'])
    expect(parseAgentText('| Measure | Cost |\n| a | b |').map((block) => block.type)).toEqual(['paragraph'])
    expect(parseAgentText('| Measure | Cost |\n| --- |').map((block) => block.type)).toEqual(['table'])
  })

  it('keeps every line of table markup that is not a table, so that none of the answer is hidden', () => {
    const [block, ...others] = parseAgentText('| Measure | Cost |\n| Boilers | $1 |\n| Chiller | $2 |\n| Roof | $3 |')

    expect(others).toEqual([])
    expect(block).toEqual({
      type: 'paragraph',
      inlines: [{ type: 'text', text: '| Measure | Cost |\n| Boilers | $1 |\n| Chiller | $2 |\n| Roof | $3 |' }],
    })
  })
})

describe('createAgentTextParser', () => {
  const answer = [
    '## Summary',
    'The building has **two boilers** [1].',
    '',
    '- Replace the boilers',
    '',
    '- Add controls [2]',
    '',
    '| Measure | Cost |',
    '| --- | ---: |',
    '| Boilers | $1 |',
    '',
    '1. First',
    '',
    '2. Second',
    'More text',
    '',
    '',
    'Done.',
  ].join('\n')

  it('gives the same blocks as parsing the whole text, at every point while the answer streams', () => {
    const parse = createAgentTextParser()
    for (let length = 0; length <= answer.length; length++) {
      expect(parse(answer.slice(0, length)), `after ${length} characters`).toEqual(parseAgentText(answer.slice(0, length)))
    }
  })

  it('starts over for a text that does not continue the last one', () => {
    const parse = createAgentTextParser()
    parse('- One\n\n- Two\n\nText')
    expect(parse('Other\n\n- One')).toEqual(parseAgentText('Other\n\n- One'))
  })
})
