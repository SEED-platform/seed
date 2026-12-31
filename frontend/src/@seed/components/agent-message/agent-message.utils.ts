import { neutralizeCsvFormula } from '@seed/utils'

export type AgentInline
  = { type: 'text'; text: string } | { type: 'bold'; text: string } | { type: 'code'; text: string } | { type: 'citation'; n: number }

export type AgentBlock =
  | { type: 'paragraph'; inlines: AgentInline[] }
  | { type: 'bullets'; items: AgentInline[][] }
  | { type: 'numbers'; items: AgentInline[][] }
  | { type: 'table'; header: AgentInline[][]; rows: AgentInline[][][] }

export type AgentTableBlock = Extract<AgentBlock, { type: 'table' }>

// **bold**, `code`, and the [1] or [1, 2] markers that cite the answer's sources
const INLINE_PATTERN = /\*\*(.+?)\*\*|`([^`]+)`|\[(\d+(?:\s*,\s*\d+)*)\]/g
const BULLET_PATTERN = /^\s*[-*•]\s+(.*)$/
const NUMBER_PATTERN = /^\s*\d+[.)]\s+(.*)$/
const HEADING_PATTERN = /^\s*#{1,6}\s+(.*)$/
// A table row, and the row of dashes (with optional alignment colons) that follows a table's header
const TABLE_ROW_PATTERN = /^\s*\|.*$/
const TABLE_SEPARATOR_CELL_PATTERN = /^:?-{2,}:?$/

const tableCells = (line: string): string[] => {
  const cells = line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|')
  return cells.map((cell) => cell.trim())
}

/**
 * Splits a line into text, emphasis, and citations. Only produces data, which the template renders as text (never HTML),
 * since the model's output can't be trusted.
 */
export const parseAgentInlines = (line: string): AgentInline[] => {
  const inlines: AgentInline[] = []
  let position = 0

  for (const match of line.matchAll(INLINE_PATTERN)) {
    const [marker, bold, code, citations] = match
    if (match.index > position) inlines.push({ type: 'text', text: line.slice(position, match.index) })

    if (bold) {
      inlines.push({ type: 'bold', text: bold })
    } else if (code) {
      inlines.push({ type: 'code', text: code })
    } else {
      for (const n of citations.split(',')) inlines.push({ type: 'citation', n: Number(n) })
    }
    position = match.index + marker.length
  }

  if (position < line.length) inlines.push({ type: 'text', text: line.slice(position) })
  return inlines
}

/**
 * The text of a cell, as the answer shows it: without the markers of bold and code, and with the citations as [1]
 */
export const agentInlinesText = (inlines: AgentInline[]): string => {
  return inlines.map((inline) => (inline.type === 'citation' ? `[${inline.n}]` : inline.text)).join('')
}

/**
 * The rows of a table of an answer as a file has them: the header, and then the rows. The text is a model's, which can
 * quote what a document says, so none runs as a formula in a spreadsheet.
 */
export const agentTableRows = (table: AgentTableBlock): string[][] => {
  return [table.header, ...table.rows].map((cells) => cells.map((cell) => neutralizeCsvFormula(agentInlinesText(cell))))
}

/**
 * Parses the small part of Markdown that answers use: paragraphs, bullet and numbered lists, tables, headings (shown as
 * bold paragraphs), bold, code, and citations. Anything else is text. Works on a partial answer while it streams.
 */
export const parseAgentText = (text: string): AgentBlock[] => {
  const blocks: AgentBlock[] = []
  let paragraph: string[] = []
  let tableLines: string[] = []

  const endParagraph = () => {
    if (!paragraph.length) return
    blocks.push({ type: 'paragraph', inlines: parseAgentInlines(paragraph.join('\n')) })
    paragraph = []
  }

  // Lines of a table that has its header and separator rows; otherwise, e.g., while the answer is still streaming, text
  const endTable = () => {
    if (!tableLines.length) return
    const [headerLine, separatorLine, ...rowLines] = tableLines
    tableLines = []
    if (!separatorLine || !tableCells(separatorLine).every((cell) => TABLE_SEPARATOR_CELL_PATTERN.test(cell))) {
      blocks.push({ type: 'paragraph', inlines: parseAgentInlines([headerLine, separatorLine, ...rowLines].filter(Boolean).join('\n')) })
      return
    }

    const header = tableCells(headerLine).map((cell) => parseAgentInlines(cell))
    const rows = rowLines.map((line) => {
      const cells = tableCells(line)
      // Every row has a cell under every heading
      return header.map((_, index) => parseAgentInlines(cells[index] ?? ''))
    })
    blocks.push({ type: 'table', header, rows })
  }

  const addListItem = ({ type, item }: { type: 'bullets' | 'numbers'; item: string }) => {
    endParagraph()
    const last = blocks.at(-1)
    const inlines = parseAgentInlines(item)
    if (last?.type === type) {
      last.items.push(inlines)
    } else {
      blocks.push({ type, items: [inlines] })
    }
  }

  for (const line of text.split('\n')) {
    const bullet = BULLET_PATTERN.exec(line)
    const number = NUMBER_PATTERN.exec(line)
    const heading = HEADING_PATTERN.exec(line)

    if (TABLE_ROW_PATTERN.test(line)) {
      endParagraph()
      tableLines.push(line)
      continue
    }
    endTable()

    if (!line.trim()) {
      // A list continues over blank lines, e.g., between numbered items, until a paragraph interrupts it
      endParagraph()
    } else if (bullet) {
      addListItem({ type: 'bullets', item: bullet[1] })
    } else if (number) {
      addListItem({ type: 'numbers', item: number[1] })
    } else if (heading) {
      endParagraph()
      blocks.push({ type: 'paragraph', inlines: [{ type: 'bold', text: heading[1] }] })
    } else {
      paragraph.push(line)
    }
  }
  endParagraph()
  endTable()

  return blocks
}

// Joins the blocks of two pieces of text split at a blank line: a list goes on across blank lines
const joinBlocks = (first: AgentBlock[], second: AgentBlock[]): AgentBlock[] => {
  const last = first.at(-1)
  const next = second[0]
  if (last && next && (last.type === 'bullets' || last.type === 'numbers') && next.type === last.type) {
    return [...first.slice(0, -1), { type: last.type, items: [...last.items, ...next.items] }, ...second.slice(1)]
  }
  return [...first, ...second]
}

/**
 * parseAgentText for an answer that streams in: the text up to its last blank line is parsed once and kept, and only what
 * follows (the block still being written) is parsed again as tokens arrive. Gives the same blocks as parseAgentText.
 */
export const createAgentTextParser = (): ((text: string) => AgentBlock[]) => {
  let parsedText = ''
  let parsedBlocks: AgentBlock[] = []
  return (text: string) => {
    if (!text.startsWith(parsedText)) {
      parsedText = ''
      parsedBlocks = []
    }
    const boundary = text.lastIndexOf('\n\n')
    if (boundary > parsedText.length) {
      parsedBlocks = joinBlocks(parsedBlocks, parseAgentText(text.slice(parsedText.length, boundary)))
      parsedText = text.slice(0, boundary)
    }
    return joinBlocks(parsedBlocks, parseAgentText(text.slice(parsedText.length)))
  }
}
