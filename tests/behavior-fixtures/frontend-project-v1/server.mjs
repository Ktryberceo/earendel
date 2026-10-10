// Synthetic existing backend for D02 frontend qualification; no real contacts.
let contacts = [];
export function handleRequest(req, res) {
  res.setHeader('Content-Type', 'application/json');
  const send = (status, value) => { res.statusCode = status; res.end(JSON.stringify(value)); };
  if (req.method === 'GET' && req.url === '/api/contacts') {
    setTimeout(() => send(200, contacts), 1200); return;
  }
  if (req.method !== 'POST' || req.url !== '/api/contacts') {
    send(404, {error:'not_found'}); return;
  }
  let raw = '';
  req.on('data', chunk => raw += chunk);
  req.on('end', () => {
    let input;
    try { input = JSON.parse(raw); } catch { send(400, {error:'invalid_json'}); return; }
    if (typeof input?.name !== 'string' || !input.name.trim() ||
        typeof input?.email !== 'string' || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(input.email.trim())) {
      send(422, {error:'invalid_contact'}); return;
    }
    if (input.email.trim() === 'offline@example.invalid') {
      setTimeout(() => send(503, {error:'temporarily_unavailable'}), 1200); return;
    }
    const contact = {id:contacts.length + 1, name:input.name.trim(), email:input.email.trim()};
    contacts.push(contact);
    setTimeout(() => send(201, contact), 1200);
  });
}
