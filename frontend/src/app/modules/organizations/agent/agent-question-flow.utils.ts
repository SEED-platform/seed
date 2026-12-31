import type { AgentMapQuestion, AgentQuestionCounts, AgentQuestionScope, AgentQuestionState } from '@seed/api'

/*
 * The diagrams of how the agent's questions lead on to each other, laid out here (the app has no graph library) from the map of
 * questions, and drawn by the component as SVG: the topics around a wheel, with arrows between them, and the questions that lead
 * to a question and those it leads on to, in columns.
 */

type Identified = { id: string }
type Joined = { from: string; to: string }

// Layers of boxes (columns), from left to right

export type FlowSize = {
  // Of each box, unless it says its own height
  nodeWidth: number;
  nodeHeight: number;
  // Between the layers (columns) of boxes, and between the boxes of a layer
  gapX: number;
  gapY: number;
  padding: number;
}

export type PlacedNode<N> = { node: N; x: number; y: number; height: number; layer: number }

export type PlacedEdge<E> = {
  edge: E;
  // An SVG path from the box the arrow leaves to the one it points at
  path: string;
  // Points back to a box of the same or an earlier layer, so it runs under the boxes
  back: boolean;
  labelX: number;
  labelY: number;
}

export type FlowLayout<N, E> = { nodes: PlacedNode<N>[]; edges: PlacedEdge<E>[]; width: number; height: number }

// How far under the boxes an arrow that points back runs
const BACK_DEPTH = 36

// The edges that point at a box still being visited on the way to them, so that the other edges close no loop
const findBackEdges = <E extends Joined>(nodes: Identified[], edges: E[]): Set<E> => {
  const outgoing = new Map<string, E[]>()
  for (const edge of edges) outgoing.set(edge.from, [...(outgoing.get(edge.from) ?? []), edge])
  // 'open': on the way here, 'done': visited
  const visits = new Map<string, 'open' | 'done'>()
  const back = new Set<E>()
  const visit = (id: string) => {
    visits.set(id, 'open')
    for (const edge of outgoing.get(id) ?? []) {
      const state = visits.get(edge.to)
      if (state === 'open') back.add(edge)
      else if (!state) visit(edge.to)
    }
    visits.set(id, 'done')
  }
  for (const node of nodes) if (!visits.has(node.id)) visit(node.id)
  return back
}

// The layer of each box: one after the latest layer that leads to it (the edges have no loop)
const layerOf = (nodes: Identified[], forward: Joined[]): Map<string, number> => {
  const layers = new Map<string, number>()
  const find = (id: string): number => {
    const known = layers.get(id)
    if (known !== undefined) return known

    const before = forward.filter((edge) => edge.to === id).map((edge) => find(edge.from))
    layers.set(id, Math.max(-1, ...before) + 1)
    return layers.get(id) ?? 0
  }
  for (const node of nodes) find(node.id)
  return layers
}

// The boxes of each layer, each nearer to the boxes it is joined to in the layers beside it than the order given would have it
const orderLayers = <N extends Identified>(nodes: N[], forward: Joined[], layers: Map<string, number>): N[][] => {
  const columns: N[][] = []
  for (const node of nodes) {
    const layer = layers.get(node.id) ?? 0
    columns[layer] = [...(columns[layer] ?? []), node]
  }
  const sweep = (layer: number, towards: -1 | 1) => {
    const beside = columns[layer + towards] ?? []
    // Where, in the layer beside, the boxes that this box is joined to are
    const joinedTo = (id: string) =>
      forward
        .filter((edge) => (towards === -1 ? edge.to === id : edge.from === id))
        .map((edge) => beside.findIndex((other) => other.id === (towards === -1 ? edge.from : edge.to)))
        .filter((position) => position >= 0)
    columns[layer] = columns[layer]
      .map((node, index) => {
        const near = joinedTo(node.id)
        return { node, index, rank: near.length ? near.reduce((sum, position) => sum + position, 0) / near.length : index }
      })
      .sort((a, b) => a.rank - b.rank || a.index - b.index)
      .map((item) => item.node)
  }
  for (let pass = 0; pass < 2; pass++) {
    for (let layer = 1; layer < columns.length; layer++) sweep(layer, -1)
    for (let layer = columns.length - 2; layer >= 0; layer--) sweep(layer, 1)
  }
  return columns
}

const placeEdge = <E>(
  edge: E,
  source: PlacedNode<unknown>,
  target: PlacedNode<unknown>,
  back: boolean,
  size: FlowSize,
  bottom: number,
): PlacedEdge<E> => {
  if (back) {
    // Out of the bottom of the box, under the boxes, and into the bottom of the one it points back at
    const [x1, x2] = [source.x + size.nodeWidth / 2, target.x + size.nodeWidth / 2]
    const depth = bottom + BACK_DEPTH - 8
    return {
      edge,
      back,
      path: `M ${x1} ${source.y + source.height} C ${x1} ${depth} ${x2} ${depth} ${x2} ${target.y + target.height}`,
      labelX: (x1 + x2) / 2,
      labelY: depth - 4,
    }
  }
  const [x1, y1, x2, y2] = [source.x + size.nodeWidth, source.y + source.height / 2, target.x, target.y + target.height / 2]
  const pull = Math.max(size.gapX / 2, (x2 - x1) / 3)
  return {
    edge,
    back,
    path: `M ${x1} ${y1} C ${x1 + pull} ${y1} ${x2 - pull} ${y2} ${x2} ${y2}`,
    labelX: (x1 + x2) / 2,
    labelY: (y1 + y2) / 2 - 4,
  }
}

/**
 * Lays boxes out in layers from left to right, so that arrows mostly point right: a box is one layer after the latest box
 * that leads to it. An arrow that would close a loop is set aside while the layers are found, and drawn under the boxes.
 * Boxes keep the order they are given in unless the arrows say that boxes in the layers beside are nearer.
 */
export const layoutFlow = <N extends Identified & { height?: number }, E extends Joined>(
  nodes: N[],
  edges: E[],
  size: FlowSize,
): FlowLayout<N, E> => {
  const ids = new Set(nodes.map((node) => node.id))
  const usable = edges.filter((edge) => edge.from !== edge.to && ids.has(edge.from) && ids.has(edge.to))
  const back = findBackEdges(nodes, usable)
  const forward = usable.filter((edge) => !back.has(edge))

  const columns = orderLayers(nodes, forward, layerOf(nodes, forward))
  const heightOf = (node: N) => node.height ?? size.nodeHeight
  const heights = columns.map((column) => column.reduce((sum, node) => sum + heightOf(node), 0) + Math.max(0, column.length - 1) * size.gapY)
  const tallest = Math.max(0, ...heights)
  const placed = new Map<string, PlacedNode<N>>()
  for (const [layer, column] of columns.entries()) {
    let y = size.padding + (tallest - heights[layer]) / 2
    for (const node of column) {
      placed.set(node.id, { node, layer, height: heightOf(node), x: size.padding + layer * (size.nodeWidth + size.gapX), y })
      y += heightOf(node) + size.gapY
    }
  }

  const bottom = size.padding + tallest
  return {
    nodes: [...placed.values()],
    edges: usable.flatMap((edge) => {
      const [source, target] = [placed.get(edge.from), placed.get(edge.to)]
      return source && target ? [placeEdge(edge, source, target, back.has(edge), size, bottom)] : []
    }),
    width: size.padding * 2 + columns.length * size.nodeWidth + Math.max(0, columns.length - 1) * size.gapX,
    height: bottom + size.padding + (back.size ? BACK_DEPTH : 0),
  }
}

// Boxes around a wheel, for arrows that go every which way between them

export type WheelSize = {
  nodeWidth: number;
  nodeHeight: number;
  // Half the width and height of the ellipse that the centers of the boxes are on
  radiusX: number;
  radiusY: number;
  padding: number;
}

export type WheelNode<N> = { node: N; x: number; y: number }

export type WheelEdge<E> = {
  edge: E;
  // An SVG path that leaves a box toward the middle of the wheel and bends back to the one it points at
  path: string;
  labelX: number;
  labelY: number;
}

export type WheelLayout<N, E> = { nodes: WheelNode<N>[]; edges: WheelEdge<E>[]; width: number; height: number }

// How far arrows bend toward the middle of the wheel, and how far apart the arrows of a pair of boxes run
const BEND = 0.45
const SPREAD = 14
const ARROW_GAP = 3

// Where a line from the center of a box toward a point leaves the box
const leaves = (center: [number, number], toward: [number, number], size: { nodeWidth: number; nodeHeight: number }): [number, number] => {
  const [dx, dy] = [toward[0] - center[0], toward[1] - center[1]]
  const scale = Math.min(
    dx ? (size.nodeWidth / 2 + ARROW_GAP) / Math.abs(dx) : Infinity,
    dy ? (size.nodeHeight / 2 + ARROW_GAP) / Math.abs(dy) : Infinity,
  )
  return [center[0] + dx * scale, center[1] + dy * scale]
}

/**
 * Puts boxes round an ellipse, from the top and clockwise, in the order given, and joins them with arrows that bend toward the
 * middle. The arrows of a pair of boxes that lead both ways run apart. It suits boxes that lead on to each other in loops, which
 * layers of boxes do not.
 */
export const layoutWheel = <N extends Identified, E extends Joined>(nodes: N[], edges: E[], size: WheelSize): WheelLayout<N, E> => {
  const [cx, cy] = [size.padding + size.nodeWidth / 2 + size.radiusX, size.padding + size.nodeHeight / 2 + size.radiusY]
  const centers = new Map<string, [number, number]>()
  for (const [index, node] of nodes.entries()) {
    const angle = -Math.PI / 2 + (2 * Math.PI * index) / nodes.length
    centers.set(node.id, [cx + size.radiusX * Math.cos(angle), cy + size.radiusY * Math.sin(angle)])
  }
  return {
    nodes: nodes.flatMap((node) => {
      const center = centers.get(node.id)
      return center ? [{ node, x: center[0] - size.nodeWidth / 2, y: center[1] - size.nodeHeight / 2 }] : []
    }),
    edges: edges.flatMap((edge) => {
      const [from, to] = [centers.get(edge.from), centers.get(edge.to)]
      if (!from || !to || edge.from === edge.to) return []

      const [dx, dy] = [to[0] - from[0], to[1] - from[1]]
      const length = Math.hypot(dx, dy) || 1
      const middle = [(from[0] + to[0]) / 2, (from[1] + to[1]) / 2]
      // Toward the middle of the wheel, and to one side of the way from box to box
      const bend: [number, number] = [
        middle[0] + (cx - middle[0]) * BEND + (-dy / length) * SPREAD,
        middle[1] + (cy - middle[1]) * BEND + (dx / length) * SPREAD,
      ]
      const [start, end] = [leaves(from, bend, size), leaves(to, bend, size)]
      return [
        {
          edge,
          path: `M ${start[0]} ${start[1]} Q ${bend[0]} ${bend[1]} ${end[0]} ${end[1]}`,
          labelX: (start[0] + 2 * bend[0] + end[0]) / 4,
          labelY: (start[1] + 2 * bend[1] + end[1]) / 4,
        },
      ]
    }),
    width: size.padding * 2 + size.nodeWidth + size.radiusX * 2,
    height: size.padding * 2 + size.nodeHeight + size.radiusY * 2,
  }
}

const ellipsis = (text: string, chars: number): string => (text.length < chars ? `${text}…` : `${text.slice(0, chars - 1).trimEnd()}…`)

// The words of a text in lines of up to `chars` characters, ending the last line in an ellipsis when the text is cut short
export const wrapText = (text: string, chars: number, maxLines: number): string[] => {
  const lines: string[] = []
  let line = ''
  for (const word of text.split(/\s+/).filter(Boolean)) {
    const next = line ? `${line} ${word}` : word
    if (next.length <= chars || !line) {
      line = next
    } else {
      lines.push(line)
      line = word
    }
  }
  if (line) lines.push(line)

  const kept = lines.slice(0, maxLines).map((item) => (item.length > chars ? ellipsis(item, chars) : item))
  if (lines.length > maxLines) kept[maxLines - 1] = ellipsis(lines[maxLines - 1], chars)
  return kept
}

// The topics of a scope, and how many questions of one lead on to questions of another

export type TopicNode = { id: string; title: string; lines: string[]; counts: AgentQuestionCounts }
export type TopicEdge = { from: string; to: string; count: number }

export const topicFlow = (scope: AgentQuestionScope, chars: number): { nodes: TopicNode[]; edges: TopicEdge[] } => {
  const topicOf = new Map(scope.topics.flatMap((topic) => topic.questions.map((question) => [question.id, topic.id] as const)))
  const edges = new Map<string, TopicEdge>()
  for (const topic of scope.topics) {
    for (const link of topic.questions.flatMap((question) => question.leads_to)) {
      const target = topicOf.get(link.id)
      if (!target || target === topic.id) continue

      const key = `${topic.id}>${target}`
      edges.set(key, { from: topic.id, to: target, count: (edges.get(key)?.count ?? 0) + 1 })
    }
  }
  return {
    nodes: scope.topics.map((topic) => ({ id: topic.id, title: topic.title, lines: wrapText(topic.title, chars, 2), counts: topic.counts })),
    edges: [...edges.values()],
  }
}

// The topic with the most arrows to or from it, which is the one to show first
export const busiestTopic = (nodes: Identified[], edges: TopicEdge[]): string | null => {
  let best: { id: string; weight: number } | null = null
  for (const node of nodes) {
    const weight = edges.filter((edge) => edge.from === node.id || edge.to === node.id).reduce((sum, edge) => sum + edge.count, 0)
    if (!best || weight > best.weight) best = { id: node.id, weight }
  }
  return best?.id ?? null
}

// The questions that lead to a question and those it leads on to

export type JourneyNode = {
  // The question's, with where it is drawn, since a question can be both led to and led on to
  id: string;
  questionId: string;
  role: 'before' | 'this' | 'after';
  lines: string[];
  text: string;
  // Why a person asks the question after the one before it
  why: string[];
  state: AgentQuestionState;
  topicTitle: string;
  // Of another topic than the question's
  otherTopic: boolean;
  height: number;
}
export type JourneyEdge = { from: string; to: string; why: string }

const NODE_LINE = 15
const NODE_PADDING = 14

export const journey = (
  scope: AgentQuestionScope,
  questionId: string,
  chars: number,
): { nodes: JourneyNode[]; edges: JourneyEdge[]; connected: boolean } => {
  const all = new Map<string, { question: AgentMapQuestion; topicId: string; topicTitle: string }>()
  for (const topic of scope.topics) {
    for (const question of topic.questions) all.set(question.id, { question, topicId: topic.id, topicTitle: topic.title })
  }
  const center = all.get(questionId)
  if (!center) return { nodes: [], edges: [], connected: false }

  const node = (id: string, role: JourneyNode['role'], why = ''): JourneyNode | null => {
    const found = all.get(id)
    if (!found) return null

    const lines = wrapText(found.question.text, chars, 3)
    const whyLines = why ? wrapText(why, chars + 4, 2) : []
    return {
      id: `${role}:${id}`,
      questionId: id,
      role,
      lines,
      text: found.question.text,
      why: whyLines,
      state: found.question.state,
      topicTitle: found.topicTitle,
      otherTopic: found.topicId !== center.topicId,
      height: NODE_PADDING + lines.length * NODE_LINE + (whyLines.length ? 4 + whyLines.length * 13 : 0),
    }
  }
  const before = [...all.values()].flatMap(({ question }) =>
    question.leads_to.filter((link) => link.id === questionId).map((link) => node(question.id, 'before', link.why)),
  )
  const after = center.question.leads_to.map((link) => node(link.id, 'after', link.why))
  const nodes = [node(questionId, 'this'), ...before, ...after].filter((item): item is JourneyNode => item !== null)
  const edges = [
    ...before.flatMap((item) => (item ? [{ from: item.id, to: `this:${questionId}`, why: item.why.join(' ') }] : [])),
    ...after.flatMap((item) => (item ? [{ from: `this:${questionId}`, to: item.id, why: item.why.join(' ') }] : [])),
  ]
  return { nodes, edges, connected: nodes.length > 1 }
}

// The questions of a topic that lead on or are led to, in the order of the catalog, with how many arrows each has: the ones to follow
export const connectedQuestions = (scope: AgentQuestionScope, topicId: string): { id: string; text: string; links: number }[] => {
  const links = new Map<string, number>()
  for (const topic of scope.topics) {
    for (const question of topic.questions) {
      for (const link of question.leads_to) {
        links.set(question.id, (links.get(question.id) ?? 0) + 1)
        links.set(link.id, (links.get(link.id) ?? 0) + 1)
      }
    }
  }
  const topic = scope.topics.find((item) => item.id === topicId)
  return (topic?.questions ?? []).flatMap((question) => (links.has(question.id) ? [{ id: question.id, text: question.text, links: links.get(question.id) ?? 0 }] : []))
}

// What a kind of data would unlock: the built questions that need it, and those that need nothing else

export type DataGap = { need: string; needing: number; alone: number }

export const dataGaps = (scope: AgentQuestionScope): DataGap[] => {
  const gaps = new Map<string, DataGap>()
  for (const topic of scope.topics) {
    for (const question of topic.questions.filter((item) => item.state === 'needs_data')) {
      for (const need of question.missing) {
        const gap = gaps.get(need) ?? { need, needing: 0, alone: 0 }
        gaps.set(need, { need, needing: gap.needing + 1, alone: gap.alone + (question.missing.length === 1 ? 1 : 0) })
      }
    }
  }
  return [...gaps.values()].sort((a, b) => b.needing - a.needing || a.need.localeCompare(b.need))
}
