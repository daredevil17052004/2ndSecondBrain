export const examples = [
  { id: 'sample-research', type: 'markdown', title: 'Design research notes', source_date: '2026-06-14',
    text: 'Five interviews pointed to the same friction: people remember saving useful material, but forget where they saved it. Participants asked for plain-language search and a way to trace an answer back to an original source. The next research round will compare keyword search with a source-grounded assistant.' },
  { id: 'sample-brief', type: 'pdf', title: 'Product strategy brief', source_date: '2026-06-12', page: 1,
    text: 'The first release focuses on three workflows: capturing knowledge, finding it again, and tracing an answer back to a source. The release target is July 15. Success will be measured by how often users find a useful source on their first query.' },
  { id: 'sample-article', type: 'bookmark', title: 'A field guide to digital gardening', source_date: '2026-06-10',
    text: 'A digital garden is a collection of interconnected notes that grow over time. Rather than arranging everything chronologically, gardeners connect ideas with links and revisit notes as their understanding changes. Start by capturing a small idea in your own words and link it to something you already know.' },
  { id: 'sample-weekly', type: 'note', title: 'Weekly planning notes', source_date: '2026-06-08',
    text: 'This week’s priorities are to synthesize interview findings, review the product strategy, and set up a personal knowledge workspace. Friday is reserved for reviewing sources and choosing the next experiments.' },
];

export const starterQuestions = [
  'What did we learn from research?',
  'Summarize my planning notes',
  'What are the key product priorities?',
];

export const typeLabels = { markdown: 'Markdown', pdf: 'PDF', bookmark: 'Bookmark', note: 'Note' };

export async function api(path, options) {
  const response = await fetch('/v1' + path, { cache: 'no-store', ...options });
  if (!response.ok) {
    let detail;
    try { detail = (await response.json()).detail; } catch {}
    if (Array.isArray(detail)) detail = detail.map(item => item.msg.replace(/^Value error, /, '')).join(' ');
    const error = new Error(detail || (response.status === 413 ? 'The upload is too large.' : 'The workspace request failed. Please try again.'));
    error.status = response.status;
    throw error;
  }
  return response;
}

export function json(body) {
  return { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
}

export async function readEvents(response, onEvent) {
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = '';
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += value;
      let boundary;
      while ((boundary = buffer.indexOf('\n\n')) !== -1) {
        const message = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        const event = message.match(/^event: (.+)$/m)?.[1];
        const data = message.match(/^data: (.+)$/m)?.[1];
        if (event && data) onEvent(event, JSON.parse(data));
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
  }
}

export function previewSearch(question, filter) {
  const skip = new Set('what did we my a the how to from about notes are is of in tell me can you and when on summarize summary'.split(' '));
  const terms = (question.toLowerCase().match(/[a-z]+/g) || []).filter(word => !skip.has(word));
  return examples.filter(doc => !filter || doc.type === filter)
    .map(doc => ({ ...doc, score: terms.reduce((sum, term) => sum + Number(doc.text.toLowerCase().includes(term)) +
      2 * Number(doc.title.toLowerCase().includes(term)), 0) }))
    .filter(doc => doc.score > 0)
    .sort((a, b) => b.score - a.score)
    .slice(0, 3)
    .map((doc, index) => ({ ...doc, document_id: doc.id, label: index + 1 }));
}

export function displayDate(value) {
  if (!value) return '—';
  const date = new Date(value.length === 10 ? value + 'T00:00:00Z' : value.endsWith('Z') || /[+-]\d\d:\d\d$/.test(value) ? value : value + 'Z');
  return new Intl.DateTimeFormat('en', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' }).format(date);
}
