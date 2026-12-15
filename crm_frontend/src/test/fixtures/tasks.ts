/**
 * Three tasks, dated relative to now.
 *
 * The dates were written out once and the "today" task drifted into "overdue"
 * the moment the clock passed midnight, which is a test that fails for a reason
 * that has nothing to do with the code. Relative dates keep the fixture meaning
 * what it says.
 */
const at = (days: number, hour = 18) => {
  const date = new Date();
  date.setDate(date.getDate() + days);
  date.setHours(hour, 0, 0, 0);
  return date.toISOString();
};

const base = {
  owner_id: 1,
  created_by: 1,
  notes: null,
  status: 'open',
  completed_at: null,
  lead_id: null,
  conversation_id: null,
};

export default [
  {
    ...base,
    id: 1,
    title: 'Send the GST invoice copy',
    due_at: at(-2),
    contact_id: 3,
    deal_id: null,
    created_at: at(-3),
    updated_at: at(-3),
  },
  {
    ...base,
    id: 2,
    title: 'Call about the ledger order',
    due_at: at(0, 23),
    contact_id: null,
    deal_id: 9,
    created_at: at(-1),
    updated_at: at(-1),
  },
  {
    ...base,
    id: 3,
    title: 'Ask about the renewal',
    due_at: null,
    contact_id: null,
    deal_id: null,
    lead_id: 7,
    created_at: at(-1),
    updated_at: at(-1),
  },
];
