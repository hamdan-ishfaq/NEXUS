// What happened to the outgoing reply, in words, and what a person can do now.
function view(item) {
  const { status, to, error } = item.delivery
  const lead = item.status === 'auto_handled' ? 'Handled automatically' : 'Approved'
  const off = {
    text: `${lead}, sending is switched off`,
    next: 'The reply is kept here. Once an administrator switches sending on, you can send it from this screen.',
  }
  const sendNow = { action: 'send', label: 'Send now' }
  switch (status) {
    case 'held':
      return item.sending_enabled
        ? { text: `${lead}, not sent: sending was off at the time`, next: `Send it to ${to} now, or leave it.`, actions: [sendNow] }
        : off
    case 'pending':
      if (!item.sending_enabled) return off
      return { text: error ? `Waiting to try again. ${error}` : `${lead}, waiting to be sent`, next: 'Nothing to do. This updates by itself.' }
    case 'sending':
      return { text: 'Sending', next: 'Nothing to do. This updates by itself.' }
    case 'sent':
      return { text: `Reply sent to ${to}`, next: 'Nothing else to do.' }
    case 'failed':
      return {
        problem: true, text: `Not sent. ${error || ''}`,
        next: 'The customer has not received it. Try again once the problem is fixed.',
        actions: [{ ...sendNow, label: 'Try sending again' }],
      }
    case 'unclear':
      return {
        problem: true, text: error,
        next: 'Look in the mailbox first, then tell NEXUS what happened.',
        actions: [
          { action: 'mark_sent', label: 'It arrived' },
          { action: 'send', label: 'Send again (may arrive twice)' },
        ],
      }
    default:
      return { text: `${lead}. No reply address, so nothing will be sent.`, next: 'Copy the reply and answer the customer yourself.' }
  }
}

export default function Delivery({ item, busy, onAction }) {
  const { text, next, actions, problem } = view(item)
  return (
    <div className={problem ? 'problem' : 'good'}>
      <p role="status" className="font-semibold">{text}</p>
      <p className="small">{next}</p>
      {actions && onAction && (
        <div className="flex flex-wrap gap-2 mt-2">
          {actions.map(({ action, label }) => (
            <button key={action} type="button" className="btn btn-secondary" disabled={busy} onClick={() => onAction(action)}>
              {label}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
