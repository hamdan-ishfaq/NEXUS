// Turns statuses and route reasons into plain sentences.
export const STEPS = [
  ['triage', 'Sort'],
  ['context', 'Look up'],
  ['research', 'Gather facts'],
  ['draft', 'Write draft'],
  ['quality', 'Check'],
  ['router', 'Decide'],
]

export const CATEGORY = {
  support: 'Support question', billing: 'Billing question', sales: 'Sales question', complaint: 'Complaint',
  partnership: 'Partnership offer', document: 'Document', unknown: 'Unclear topic',
}
export const categoryName = value => (value ? CATEGORY[String(value).toLowerCase().replace('itemcategory.', '')] || value : '')

export const urgencyName = value => (value ? ['Not urgent', 'Low urgency', 'Normal urgency', 'Urgent', 'Very urgent'][value - 1] : '')

const STATUS = {
  streaming: 'Saving', pending: 'Queued', triaging: 'In progress', pending_human: 'Waiting for you',
  auto_handled: 'Handled automatically', approved: 'Approved', rejected: 'Rejected', failed: 'Failed', error: 'Not saved',
}
export const statusName = status => STATUS[status] || status

const outOf100 = score => Math.round(Number(score) * 100)

export function explainReason(reason, { sources } = {}) {
  const text = reason || ''
  if (text.startsWith('Would have been automatic')) {
    return text.includes('sending is switched off')
      ? 'The draft passed the check, but e-mail sending is switched off. Read it and decide.'
      : 'The draft passed the check and could have gone out on its own, but replies without a person are switched off.'
  }
  const low = text.match(/Quality score ([\d.]+) below ([\d.]+)/)
  if (low) {
    const found = sources === 0 ? ' Nothing in your documents matched this message.' : ''
    return `The check gave this draft ${outOf100(low[1])} out of 100. It needs ${outOf100(low[2])} to go without you.${found}`
  }
  if (text.startsWith('A document search found no usable evidence')) return 'Your document search found nothing to support an answer, or could not be reached. Check the draft and the look-ups, then answer it yourself.'
  if (text.startsWith('The message claims an approval')) return 'The message says something was already approved or ordered. Nobody here confirmed that, so nothing was proposed. Check it before you promise anything.'
  if (text.startsWith('An action needs approval')) return 'The draft comes with something to do in your systems. Nothing happens until you tick it and approve.'
  if (text.startsWith('The documents and tools do not settle')) return 'Neither your documents nor a look-up answers this fully. Read the draft and complete it yourself.'
  const category = text.match(/Category '(.+)' is not auto-handled/)
  if (category) return `This was sorted as "${categoryName(category[1]).toLowerCase()}". A person always answers those.`
  if (text.startsWith('Document extraction')) return 'A person always checks what was read from a document.'
  if (text.includes('missing')) return 'The check could not finish, so a person decides.'
  if (text.includes('auto-handled')) return 'The draft passed the check and replies without a person are switched on.'
  return text.replace(' — queued for human review', '') || 'A person decides.'
}
