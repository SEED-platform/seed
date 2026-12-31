import type { AgentMapQuestion, AgentQuestionScope } from '@seed/api'
import { busiestTopic, connectedQuestions, dataGaps, journey, layoutFlow, layoutWheel, topicFlow, wrapText } from './agent-question-flow.utils'

const SIZE = { nodeWidth: 100, nodeHeight: 40, gapX: 60, gapY: 20, padding: 10 }
const node = (id: string) => ({ id })
const edge = (from: string, to: string) => ({ from, to })

describe('layoutFlow', () => {
  const layers = (ids: string[], edges: { from: string; to: string }[]) => {
    const layout = layoutFlow(ids.map(node), edges, SIZE)
    return { layout, layer: Object.fromEntries(layout.nodes.map((placed) => [placed.node.id, placed.layer])) }
  }

  it('puts a box one layer after the latest box that leads to it, and draws the arrow from one to the other', () => {
    const { layout, layer } = layers(['a', 'b', 'c'], [edge('a', 'b'), edge('b', 'c'), edge('a', 'c')])

    expect(layer).toEqual({ a: 0, b: 1, c: 2 })
    const [a, b] = layout.nodes
    expect(b.x - a.x).toBe(SIZE.nodeWidth + SIZE.gapX)
    expect(layout.edges[0].path.startsWith(`M ${a.x + SIZE.nodeWidth} ${a.y + SIZE.nodeHeight / 2} C`)).toBe(true)
    expect(layout.edges[0].path.endsWith(`${b.x} ${b.y + SIZE.nodeHeight / 2}`)).toBe(true)
    expect(layout.width).toBe(2 * SIZE.padding + 3 * SIZE.nodeWidth + 2 * SIZE.gapX)
  })

  it('stacks the boxes of a layer apart, and sizes the diagram to the tallest layer', () => {
    const { layout, layer } = layers(['a', 'b', 'c', 'd'], [edge('a', 'b'), edge('a', 'c'), edge('b', 'd'), edge('c', 'd')])

    expect(layer).toEqual({ a: 0, b: 1, c: 1, d: 2 })
    const [b, c] = layout.nodes.filter((placed) => placed.layer === 1)
    expect(Math.abs(b.y - c.y)).toBe(SIZE.nodeHeight + SIZE.gapY)
    expect(layout.height).toBe(2 * SIZE.padding + 2 * SIZE.nodeHeight + SIZE.gapY)
    // The single boxes sit between the two
    expect(layout.nodes.find((placed) => placed.node.id === 'a').y).toBe(SIZE.padding + (SIZE.nodeHeight + SIZE.gapY) / 2)
  })

  it('gives a box the height it says it has, and centers each layer on the tallest', () => {
    const layout = layoutFlow([{ id: 'a', height: 20 }, { id: 'b', height: 80 }, { id: 'c', height: 30 }], [edge('a', 'c'), edge('b', 'c')], SIZE)

    const at = (id: string) => layout.nodes.find((placed) => placed.node.id === id)
    expect(at('b').y - at('a').y).toBe(20 + SIZE.gapY)
    expect(at('a').height).toBe(20)
    expect(layout.height).toBe(2 * SIZE.padding + 20 + SIZE.gapY + 80)
    // c, in the next layer, is centered on the layer of a and b, which is 120 tall
    expect(at('c').y).toBe(SIZE.padding + (120 - 30) / 2)
  })

  it('sets an arrow that would close a loop aside, and draws it under the boxes', () => {
    const { layout, layer } = layers(['a', 'b'], [edge('a', 'b'), edge('b', 'a')])

    expect(layer).toEqual({ a: 0, b: 1 })
    expect(layout.edges.map((placed) => placed.back)).toEqual([false, true])
    expect(layout.height).toBeGreaterThan(2 * SIZE.padding + SIZE.nodeHeight)
    const back = layout.edges[1]
    expect(back.path.startsWith(`M ${SIZE.padding + SIZE.nodeWidth + SIZE.gapX + SIZE.nodeWidth / 2} ${SIZE.padding + SIZE.nodeHeight} C`)).toBe(true)
  })

  it('leaves out arrows to a box itself or to one that is not there, and keeps boxes without arrows', () => {
    const { layout, layer } = layers(['a', 'b'], [edge('a', 'a'), edge('a', 'nothing'), edge('nothing', 'b')])

    expect(layout.edges).toEqual([])
    expect(layer).toEqual({ a: 0, b: 0 })
  })

  it('puts a box nearer to the boxes it is joined to than the order it was given in', () => {
    const { layout } = layers(['p', 'q', 'x', 'y'], [edge('p', 'y'), edge('q', 'x')])

    const y = (id: string) => layout.nodes.find((placed) => placed.node.id === id).y
    expect(y('y')).toBeLessThan(y('x'))
  })

  it('has nothing to draw without boxes', () => {
    expect(layoutFlow([], [], SIZE)).toMatchObject({ nodes: [], edges: [], width: 2 * SIZE.padding })
  })
})

describe('layoutWheel', () => {
  const WHEEL = { nodeWidth: 100, nodeHeight: 40, radiusX: 200, radiusY: 120, padding: 10 }
  const middle = [WHEEL.padding + WHEEL.nodeWidth / 2 + WHEEL.radiusX, WHEEL.padding + WHEEL.nodeHeight / 2 + WHEEL.radiusY]
  const numbers = (path: string) => path.match(/-?\d+(\.\d+)?/g).map(Number)
  const centerOf = (placed: { x: number; y: number }) => [placed.x + WHEEL.nodeWidth / 2, placed.y + WHEEL.nodeHeight / 2]
  const near = (found: number[], wanted: number[]) => found.every((value, index) => Math.abs(value - wanted[index]) < 1e-6)
  const inside = ([x, y]: number[], placed: { x: number; y: number }) =>
    x > placed.x && x < placed.x + WHEEL.nodeWidth && y > placed.y && y < placed.y + WHEEL.nodeHeight

  it('puts the boxes round the wheel from the top, clockwise, and sizes the diagram to hold them', () => {
    const layout = layoutWheel(['a', 'b', 'c', 'd'].map(node), [], WHEEL)

    const [top, right, bottom, left] = layout.nodes.map(centerOf)
    expect(near(top, [middle[0], middle[1] - WHEEL.radiusY])).toBe(true)
    expect(near(right, [middle[0] + WHEEL.radiusX, middle[1]])).toBe(true)
    expect(near(bottom, [middle[0], middle[1] + WHEEL.radiusY])).toBe(true)
    expect(near(left, [middle[0] - WHEEL.radiusX, middle[1]])).toBe(true)
    expect(layout.width).toBe(2 * WHEEL.padding + WHEEL.nodeWidth + 2 * WHEEL.radiusX)
    expect(layout.height).toBe(2 * WHEEL.padding + WHEEL.nodeHeight + 2 * WHEEL.radiusY)
  })

  it('draws an arrow from outside one box to outside the other, and apart from the arrow back', () => {
    const layout = layoutWheel(['a', 'b', 'c'].map(node), [edge('a', 'b'), edge('b', 'a')], WHEEL)

    const [a, b] = layout.nodes
    const [forward, backward] = layout.edges
    for (const placed of layout.edges) {
      const [startX, startY, , , endX, endY] = numbers(placed.path)
      expect([inside([startX, startY], a), inside([startX, startY], b), inside([endX, endY], a), inside([endX, endY], b)]).toEqual([false, false, false, false])
      expect(placed.path).toMatch(/^M .* Q .*/)
    }
    expect(forward.path).not.toBe(backward.path)
    expect(forward.labelX).not.toBe(backward.labelX)
  })

  it('leaves out arrows to a box itself or to one that is not there', () => {
    expect(layoutWheel(['a', 'b'].map(node), [edge('a', 'a'), edge('a', 'nothing')], WHEEL).edges).toEqual([])
  })

  it('has nothing to draw without boxes', () => {
    expect(layoutWheel([], [], WHEEL)).toMatchObject({ nodes: [], edges: [] })
  })
})

describe('wrapText', () => {
  it('breaks a text into lines of whole words', () => {
    expect(wrapText('Which buildings are larger than 100,000 sqft?', 16, 4)).toEqual(['Which buildings', 'are larger than', '100,000 sqft?'])
  })

  it('ends the last line in an ellipsis when the text is cut short', () => {
    expect(wrapText('Which buildings are larger than 100,000 sqft?', 16, 2)).toEqual(['Which buildings', 'are larger than…'])
  })

  it('cuts a word that is longer than a line, and has no lines for no words', () => {
    expect(wrapText('Characterization words', 10, 3)).toEqual(['Character…', 'words'])
    expect(wrapText('  ', 10, 3)).toEqual([])
  })
})

const question = (id: string, overrides: Partial<AgentMapQuestion> = {}): AgentMapQuestion => ({
  id,
  text: `Question ${id}?`,
  intent: 'filter',
  support: 'supported',
  interest: 'medium',
  state: 'available',
  requires: [],
  missing: [],
  notes: '',
  leads_to: [],
  ...overrides,
})
const leads = (...ids: string[]) => ids.map((id) => ({ id, text: `Question ${id}?`, why: `Why ${id}` }))
const counts = { questions: 0, available: 0, needs_data: 0, planned: 0 }

const SCOPE: AgentQuestionScope = {
  agent: 'inventory',
  counts,
  topics: [
    {
      id: 'size',
      title: 'Size and age of the buildings',
      summary: '',
      counts,
      questions: [question('s1', { leads_to: leads('s2', 'e1') }), question('s2', { leads_to: leads('e2') }), question('s3')],
    },
    {
      id: 'energy',
      title: 'Energy',
      summary: '',
      counts,
      questions: [
        question('e1', { state: 'needs_data', missing: ['meters', 'column:site_eui'], leads_to: leads('s1') }),
        question('e2', { state: 'needs_data', missing: ['meters'] }),
        question('e3', { state: 'planned', support: 'planned' }),
      ],
    },
    { id: 'alone', title: 'Alone', summary: '', counts, questions: [question('a1', { state: 'needs_data', missing: ['labels'] })] },
  ],
}

describe('topicFlow', () => {
  it('counts the questions of a topic that lead on to questions of another, and not those that stay in the topic', () => {
    const { nodes, edges } = topicFlow(SCOPE, 20)

    expect(nodes.map((item) => item.id)).toEqual(['size', 'energy', 'alone'])
    expect(nodes[0].lines).toEqual(['Size and age of the', 'buildings'])
    expect(edges).toEqual([
      { from: 'size', to: 'energy', count: 2 },
      { from: 'energy', to: 'size', count: 1 },
    ])
  })
})

describe('journey', () => {
  it('has the questions that lead to a question and those it leads on to, with why, and the question between', () => {
    const { nodes, edges, connected } = journey(SCOPE, 's1', 24)

    expect(connected).toBe(true)
    expect(nodes.map((item) => [item.id, item.role])).toEqual([
      ['this:s1', 'this'],
      ['before:e1', 'before'],
      ['after:s2', 'after'],
      ['after:e1', 'after'],
    ])
    expect(edges).toEqual([
      { from: 'before:e1', to: 'this:s1', why: 'Why s1' },
      { from: 'this:s1', to: 'after:s2', why: 'Why s2' },
      { from: 'this:s1', to: 'after:e1', why: 'Why e1' },
    ])
  })

  it('says which questions are of another topic, and makes room for what a box says about why', () => {
    const { nodes } = journey(SCOPE, 's1', 24)

    expect(nodes.map((item) => item.otherTopic)).toEqual([false, true, false, true])
    expect(nodes[1]).toMatchObject({ topicTitle: 'Energy', state: 'needs_data', why: ['Why s1'] })
    expect(nodes[1].height).toBeGreaterThan(nodes[0].height)
    expect(nodes[0].why).toEqual([])
  })

  it('draws a question that is led to and led on to twice, once on each side', () => {
    const { nodes } = journey({ ...SCOPE, topics: [SCOPE.topics[0], SCOPE.topics[1]] }, 'e1', 24)

    expect(nodes.map((item) => item.id)).toEqual(['this:e1', 'before:s1', 'after:s1'])
  })

  it('is not connected for a question that leads nowhere and that nothing leads to, and has nothing for an unknown one', () => {
    expect(journey(SCOPE, 's3', 24)).toMatchObject({ connected: false, edges: [], nodes: [{ id: 'this:s3' }] })
    expect(journey(SCOPE, 'nothing', 24)).toEqual({ nodes: [], edges: [], connected: false })
  })
})

describe('connectedQuestions', () => {
  it("lists the topic's questions that lead on or are led to, with how many arrows each has", () => {
    expect(connectedQuestions(SCOPE, 'size')).toEqual([
      { id: 's1', text: 'Question s1?', links: 3 },
      { id: 's2', text: 'Question s2?', links: 2 },
    ])
    expect(connectedQuestions(SCOPE, 'energy').map((item) => item.id)).toEqual(['e1', 'e2'])
    expect(connectedQuestions(SCOPE, 'alone')).toEqual([])
    expect(connectedQuestions(SCOPE, 'nothing')).toEqual([])
  })
})

describe('dataGaps', () => {
  it('counts the built questions that need each kind of data, and those it alone would unlock, most needed first', () => {
    expect(dataGaps(SCOPE)).toEqual([
      { need: 'meters', needing: 2, alone: 1 },
      { need: 'column:site_eui', needing: 1, alone: 0 },
      { need: 'labels', needing: 1, alone: 1 },
    ])
  })

  it('has none when the data supports every question that is built', () => {
    expect(dataGaps({ ...SCOPE, topics: [SCOPE.topics[0]] })).toEqual([])
  })
})

describe('busiestTopic', () => {
  it('is the topic with the most arrows to or from it, the first of equals, and none without topics', () => {
    expect(busiestTopic([{ id: 'a' }, { id: 'b' }, { id: 'c' }], [{ from: 'a', to: 'b', count: 2 }, { from: 'c', to: 'b', count: 3 }])).toBe('b')
    expect(busiestTopic([{ id: 'a' }, { id: 'b' }], [])).toBe('a')
    expect(busiestTopic([], [])).toBeNull()
  })
})
