import { describe, expect, it } from 'vitest'
import { csvCell } from './api'

describe('lookup CSV exports', () => {
  it('preserves commas, newlines, and quotation marks inside cells', () => {
    expect(csvCell('Roof "A", Inc.')).toBe('"Roof ""A"", Inc."')
    expect(csvCell('first\nsecond')).toBe('"first\nsecond"')
    expect(csvCell(undefined)).toBe('""')
  })

  it('neutralizes spreadsheet formulas, including leading whitespace', () => {
    expect(csvCell('=cmd')).toBe(`"'=cmd"`)
    expect(csvCell('  @sum')).toBe(`"'  @sum"`)
    expect(csvCell('\ttext')).toBe(`"'\ttext"`)
  })
})
