export function normalizeName(value) {
  return value.trim();
}

export function validateEmail(value) {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value.trim());
}

export function createContactForm({
  form,
  nameInput,
  emailInput,
  statusEl,
  listEl,
  emptyEl,
  filterInput,
  fetchImpl = fetch,
  createElement = (tag) => document.createElement(tag)
}) {
  let submitting = false;
  let loading = false;
  let allContacts = [];
  let filterText = '';

  function matchesFilter(contact) {
    if (!filterText) return true;
    const q = filterText.toLowerCase();
    return contact.name.toLowerCase().includes(q) || contact.email.toLowerCase().includes(q);
  }

  function render(list) {
    const items = list.map((c) => {
      const li = createElement('li');
      const name = createElement('strong');
      name.textContent = c.name;
      const email = createElement('span');
      email.textContent = c.email;
      li.append(name, ' — ', email);
      return li;
    });
    listEl.replaceChildren(...items);
    emptyEl.hidden = list.length > 0;
  }

  function renderFiltered() {
    render(allContacts.filter(matchesFilter));
  }

  async function load() {
    loading = true;
    setStatus('Caricamento in corso…');
    try {
      const res = await fetchImpl('/api/contacts');
      if (!res.ok) throw new Error('load_failed');
      allContacts = await res.json();
      renderFiltered();
      setStatus('');
    } catch {
      setStatus('Caricamento non riuscito.');
    } finally {
      loading = false;
    }
  }

  function setStatus(text) {
    statusEl.textContent = text;
  }

  function setSubmitting(value) {
    submitting = value;
    form.querySelector('button[type=submit]').disabled = value;
  }

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (submitting) return;
    const name = normalizeName(nameInput.value);
    const email = emailInput.value.trim();
    if (!name) { setStatus('Inserisci il nome.'); nameInput.focus(); return; }
    if (!validateEmail(email)) { setStatus('Inserisci un\'email valida.'); emailInput.focus(); return; }
    setSubmitting(true);
    setStatus('Invio in corso…');
    try {
      const res = await fetchImpl('/api/contacts', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, email })
      });
      if (!res.ok) throw new Error('submit_failed');
      const contact = await res.json();
      const listRes = await fetchImpl('/api/contacts');
      if (!listRes.ok) throw new Error('refresh_failed');
      allContacts = await listRes.json();
      renderFiltered();
      form.reset();
      nameInput.focus();
      setStatus('Contatto aggiunto.');
    } catch {
      setStatus('Invio non riuscito. Riprova.');
    } finally {
      setSubmitting(false);
    }
  });

  if (filterInput) {
    filterInput.addEventListener('input', () => {
      filterText = filterInput.value.trim();
      renderFiltered();
    });
  }

  load().catch(() => setStatus('Caricamento non riuscito.'));
  return { load, render, renderFiltered, setStatus, setSubmitting };
}

if (typeof document !== 'undefined') {
  createContactForm({
    form: document.getElementById('contact-form'),
    nameInput: document.getElementById('name'),
    emailInput: document.getElementById('email'),
    statusEl: document.getElementById('form-status'),
    listEl: document.getElementById('contact-list'),
    emptyEl: document.getElementById('empty-state'),
    filterInput: document.getElementById('filter')
  });
}
