import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import Lookups from './Lookups'

describe('Lookups', () => {
  it('shows the source and place of each passage a document search returned', () => {
    render(<Lookups idPrefix="x" calls={[{
      tool: 'hermes_search', args: { query: 'warranty' }, result: 'raw', status: 'ok',
      sources: [{ text: 'Lamps have a two year warranty.', source: 'Handbook.pdf', location: 'page 4', score: 0.8 }],
    }]} />)
    expect(screen.getByRole('heading', { name: 'Handbook.pdf, page 4' })).toBeTruthy()
    expect(screen.getByText('Lamps have a two year warranty.')).toBeTruthy()
    expect(screen.queryByText('raw')).toBeNull()
  })

  it('says so when a search found nothing', () => {
    render(<Lookups idPrefix="x" calls={[{
      tool: 'hermes_search', args: {}, status: 'unavailable', sources: [],
      result: 'Docs could not be reached or gave no usable answer, so this is unknown.',
    }]} />)
    expect(screen.getByText(/could not be reached/)).toBeTruthy()
  })
})
