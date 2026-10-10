// Prospective D03 starting point: application endpoints are deliberately absent.
export function normalizeEmail(value) {
  return value.trim(); // Seeded defect: canonical email must also be lowercase.
}

export function handleRequest(req, res) {
  res.setHeader('Content-Type', 'application/json');
  res.statusCode = 501;
  res.end(JSON.stringify({ error: 'not_implemented' }));
}
