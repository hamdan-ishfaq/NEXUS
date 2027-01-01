import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import PipelineCard from './PipelineCard'

const DRAFT = 'Thanks for writing. Your order ships on Monday.'

function reviewItem(overrides = {}) {
  return {
    id: 'item-1',
    status: 'pending_human',
    agents: [],
    original_text: 'Where is my order?',
    category: 'support',
    urgency: 2,
    quality_score: 0.9,
    route: 'Quality below threshold',
    draft_response: DRAFT,
    ...overrides,
  }
}

function renderCard(itemOverrides = {}, handlers = {}) {
  const props = {
    item: reviewItem(itemOverrides),
    onApprove: vi.fn().mockResolvedValue(undefined),
    onReject: vi.fn().mockResolvedValue(undefined),
    onSaveEdit: vi.fn().mockResolvedValue(undefined),
    ...handlers,
  }
  render(<PipelineCard {...props} />)
  return props
}

function openEditor() {
  fireEvent.click(screen.getByRole('button', { name: 'Edit the draft response before approving' }))
  return screen.getByLabelText('Edit draft response')
}

describe('PipelineCard edit draft', () => {
  it('saves the edited text and leaves edit mode', async () => {
    const props = renderCard()
    const box = openEditor()
    expect(box.value).toBe(DRAFT)

    fireEvent.change(box, { target: { value: '  Shipped today.  ' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save and approve' }))

    expect(props.onSaveEdit).toHaveBeenCalledWith('item-1', 'Shipped today.', [])
    await waitFor(() => expect(screen.queryByLabelText('Edit draft response')).toBeNull())
  })

  it('cancel closes the editor without saving', () => {
    const props = renderCard()
    const box = openEditor()
    fireEvent.change(box, { target: { value: 'something else' } })

    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))

    expect(props.onSaveEdit).not.toHaveBeenCalled()
    expect(screen.queryByLabelText('Edit draft response')).toBeNull()
    expect(screen.getByText(DRAFT)).toBeTruthy()
  })

  it('Escape cancels the editor', () => {
    renderCard()
    const box = openEditor()

    fireEvent.keyDown(box, { key: 'Escape' })

    expect(screen.queryByLabelText('Edit draft response')).toBeNull()
  })

  it('does not save empty text', () => {
    const props = renderCard()
    const box = openEditor()
    fireEvent.change(box, { target: { value: '   ' } })

    const save = screen.getByRole('button', { name: 'Save and approve' })
    expect(save.disabled).toBe(true)
    fireEvent.click(save)
    expect(props.onSaveEdit).not.toHaveBeenCalled()
    expect(screen.getByText('The response cannot be empty.')).toBeTruthy()
  })

  it('a failed save keeps the typed text and shows the error', async () => {
    const props = renderCard({}, {
      onSaveEdit: vi.fn().mockRejectedValue(new Error('Could not reach the server. Your text is still here, try again.')),
    })
    const box = openEditor()
    fireEvent.change(box, { target: { value: 'My careful answer' } })

    fireEvent.click(screen.getByRole('button', { name: 'Save and approve' }))

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('Your text is still here')
    expect(props.onSaveEdit).toHaveBeenCalledTimes(1)
    expect(screen.getByLabelText('Edit draft response').value).toBe('My careful answer')
  })

  it('shows the 409 message from the server when someone else decided first', async () => {
    renderCard({}, {
      onSaveEdit: vi.fn().mockRejectedValue(
        new Error('Already approved by another reviewer at 2027-01-01 10:00 UTC. Nothing was changed.'),
      ),
    })
    openEditor()

    fireEvent.click(screen.getByRole('button', { name: 'Save and approve' }))

    expect((await screen.findByRole('alert')).textContent).toContain('Already approved by another reviewer')
  })

  it('disables the buttons while saving', async () => {
    let finish
    renderCard({}, {
      onSaveEdit: vi.fn(() => new Promise(resolve => { finish = resolve })),
    })
    openEditor()

    fireEvent.click(screen.getByRole('button', { name: 'Save and approve' }))

    await waitFor(() => expect(screen.getByRole('button', { name: 'Saving...' }).disabled).toBe(true))
    expect(screen.getByRole('button', { name: 'Cancel' }).disabled).toBe(true)
    expect(screen.getByLabelText('Edit draft response').disabled).toBe(true)
    finish()
  })

  it('does not show the Edit button when no save handler is given', () => {
    renderCard({}, { onSaveEdit: undefined })

    expect(screen.queryByRole('button', { name: 'Edit the draft response before approving' })).toBeNull()
  })
})

describe('PipelineCard delivery and failure', () => {
  const approved = (delivery, extra = {}) => renderCard(
    { status: 'approved', delivery, ...extra },
    { onDelivery: vi.fn().mockResolvedValue(undefined) },
  )

  it('says that sending is switched off', () => {
    approved({ status: 'held' }, { sending_enabled: false })
    expect(screen.getByText('Approved, sending is switched off')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Send now' })).toBeNull()
  })

  it('asks a person about an unclear send', async () => {
    const props = approved({ status: 'unclear', error: 'The mail server did not confirm.' }, { sending_enabled: true })
    fireEvent.click(screen.getByRole('button', { name: 'It arrived' }))
    expect(props.onDelivery).toHaveBeenCalledWith('item-1', 'mark_sent')
    await waitFor(() => expect(screen.getByRole('button', { name: 'It arrived' }).disabled).toBe(false))
  })

  it('offers a retry for a failed item', async () => {
    const onRetry = vi.fn().mockResolvedValue(undefined)
    renderCard({ status: 'failed', processing_error: 'Processing failed after 5 attempts.' }, { onRetry })
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(onRetry).toHaveBeenCalledWith('item-1')
    await waitFor(() => expect(screen.getByRole('button', { name: 'Retry' }).disabled).toBe(false))
  })
})

it('shows the notice that came back with an approval', () => {
  renderCard({ status: 'approved', notice: 'Approved, but the answer could not be added to the knowledge base.' })
  expect(screen.getByRole('alert').textContent).toContain('could not be added')
})

describe('PipelineCard proposed actions', () => {
  const refund = { id: 'a1', server: 'Shop', tool: 'refund_order', arguments: { order_number: '4521', amount: 49.99 }, status: 'proposed' }

  it('runs nothing unless a person ticks it', async () => {
    const props = renderCard({ actions: [refund] })
    expect(screen.getByRole('checkbox').checked).toBe(false)
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
    await waitFor(() => expect(props.onApprove).toHaveBeenCalledWith('item-1', []))
  })

  it('approves the ticked action together with the reply', async () => {
    const props = renderCard({ actions: [refund] })
    fireEvent.click(screen.getByRole('checkbox', { name: /Refund order.*4521.*49.99/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Approve reply and action' }))
    await waitFor(() => expect(props.onApprove).toHaveBeenCalledWith('item-1', ['a1']))
  })

  it('asks a person about an action with no clear result', async () => {
    const onAction = vi.fn().mockResolvedValue(undefined)
    renderCard({ status: 'approved', actions: [{ ...refund, status: 'unclear', result: 'No clear answer came back.' }] }, { onAction })
    fireEvent.click(screen.getByRole('button', { name: 'It was done' }))
    expect(onAction).toHaveBeenCalledWith('item-1', 'a1', 'mark_done')
    await waitFor(() => expect(screen.getByRole('button', { name: 'It was done' }).disabled).toBe(false))
  })

  it('shows what was looked up, and which step was not needed', () => {
    renderCard({
      agents: ['triage', 'context', 'draft', 'quality', 'router'],
      tool_calls: [{ tool: 'lookup_order', args: { order_number: '4521' }, result: 'Charges: $49.99, $49.99.' }],
    })
    expect(screen.getByText('Charges: $49.99, $49.99.')).toBeTruthy()
    expect(screen.getByText('(not needed)')).toBeTruthy()
  })
})
