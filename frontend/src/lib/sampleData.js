// Invented data: a small shop, three of its documents, four customer messages and the
// answers a model gave them, stored so the start page needs no model and no server.

export const PASSAGES = {
  refunds: { source: 'Refund policy', text: 'If you were charged twice for the same order, we refund the second charge to the same card within 5 working days.' },
  returns: { source: 'Returns', text: 'Unused items can be returned within 30 days of delivery. We email a free return label on request.' },
  delivery: { source: 'Delivery', text: 'Standard delivery takes 3 to 5 working days. If a parcel is more than 5 working days late, we refund the delivery fee.' },
}

export const SAMPLES = [
  {
    id: 'charge',
    title: 'Charged twice',
    message: 'Hi, I was charged twice for order #4521. Can you sort this out?',
    category: 'billing',
    urgency: 'Soon',
    quality_score: 0.93,
    passages: ['refunds'],
    lookup: 'Order 4521: brass lamp, delivered. Two charges of $49.99.',
    proposed_actions: [{ tool: 'refund_order', label: 'Refund $49.99 for order 4521' }],
    sentences: [
      { text: 'Sorry about the double charge on order #4521.', source: null, courtesy: true },
      { text: 'We will refund the second charge to the same card.', source: 'refunds' },
      { text: 'You should see it within 5 working days.', source: 'refunds' },
    ],
  },
  {
    id: 'return',
    title: 'Return a lamp',
    message: "The lamp is lovely but it doesn't suit the room. Can I send it back? It arrived last week.",
    category: 'support',
    urgency: 'Normal',
    quality_score: 0.9,
    passages: ['returns'],
    sentences: [
      { text: 'Yes, you can return it if it is unused and within 30 days of delivery.', source: 'returns' },
      { text: 'Reply to this message and we will email you a free return label.', source: 'returns' },
    ],
  },
  {
    id: 'late',
    title: 'Angry: late parcel',
    message: 'Nine working days and still no parcel. This is the second time. Really not good enough.',
    category: 'complaint',
    urgency: 'Urgent',
    quality_score: 0.84,
    passages: ['delivery'],
    sentences: [
      { text: "I'm sorry, that is far longer than it should take.", source: null, courtesy: true },
      { text: 'Standard delivery takes 3 to 5 working days.', source: 'delivery' },
      { text: 'Because your parcel is this late, we will refund the delivery fee.', source: 'delivery' },
    ],
  },
  {
    id: 'unknown',
    title: 'Not in the documents',
    message: 'Can you engrave a name on the brass lamp before you send it?',
    category: 'sales',
    urgency: 'Normal',
    quality_score: 0.3,
    passages: [],
    sentences: [
      { text: 'Thanks for asking about engraving.', source: null, courtesy: true },
      { text: 'Yes, I believe we can arrange that for you.', source: null },
    ],
    critique: 'None of the documents says anything about engraving. The draft promises something the shop may not offer.',
  },
]

// Loaded into a new workspace with one click.
export const SAMPLE_DOCS = [
  { title: 'Refund policy', doc_type: 'policy', content: `Refund policy. ${PASSAGES.refunds.text} Refunds for returned items are made once the item reaches us.` },
  { title: 'Returns and delivery', doc_type: 'faq', content: `Returns. ${PASSAGES.returns.text}\n\nDelivery. ${PASSAGES.delivery.text}` },
]

export const SAMPLE_MESSAGES = SAMPLES.filter(s => s.id !== 'late').map(s => s.message)
export const ALL_MESSAGES = SAMPLES.map(s => s.message)
