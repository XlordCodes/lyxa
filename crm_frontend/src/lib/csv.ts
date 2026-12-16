/*
  Reading a spreadsheet the person picked.

  A tiny parser, not a dependency: comma, semicolon or tab separated, quoted
  fields with doubled quotes inside them, and a header row. Anything stranger
  than that belongs in a proper tool, and the import screen says so when the
  file has no header it can read.
*/

export interface ParsedCsv {
  headers: string[]
  rows: Record<string, string>[]
}

function pickDelimiter(line: string): string {
  const candidates = [',', ';', '\t']
  let best = ','
  let bestCount = 0
  for (const candidate of candidates) {
    const count = line.split(candidate).length - 1
    if (count > bestCount) {
      best = candidate
      bestCount = count
    }
  }
  return best
}

export function parseCsv(text: string): ParsedCsv {
  const clean = text.replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n')
  const firstLine = clean.split('\n', 1)[0] ?? ''
  const delimiter = pickDelimiter(firstLine)

  const records: string[][] = []
  let field = ''
  let row: string[] = []
  let quoted = false

  for (let i = 0; i < clean.length; i += 1) {
    const char = clean[i]
    if (quoted) {
      if (char === '"' && clean[i + 1] === '"') {
        field += '"'
        i += 1
      } else if (char === '"') {
        quoted = false
      } else {
        field += char
      }
      continue
    }
    if (char === '"') {
      quoted = true
    } else if (char === delimiter) {
      row.push(field)
      field = ''
    } else if (char === '\n') {
      row.push(field)
      records.push(row)
      row = []
      field = ''
    } else {
      field += char
    }
  }
  if (field.length > 0 || row.length > 0) {
    row.push(field)
    records.push(row)
  }

  const nonEmpty = records.filter((record) => record.some((cell) => cell.trim() !== ''))
  if (nonEmpty.length === 0) return { headers: [], rows: [] }

  const headers = nonEmpty[0].map((cell) => cell.trim())
  const rows = nonEmpty.slice(1).map((record) => {
    const mapped: Record<string, string> = {}
    headers.forEach((header, index) => {
      mapped[header] = (record[index] ?? '').trim()
    })
    return mapped
  })
  return { headers, rows }
}
