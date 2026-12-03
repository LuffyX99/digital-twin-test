document.addEventListener('DOMContentLoaded', () => {
  const search = document.getElementById('directory-search');
  const rows = document.getElementById('directory-rows');
  const status = document.getElementById('directory-status');
  const total = document.getElementById('directory-total');
  const categoryFilter = document.getElementById('directory-category');
  const syncButton = document.getElementById('sync-osm-button');
  const editor = document.getElementById('college-editor');
  const editorForm = document.getElementById('college-editor-form');
  const editorMessage = document.getElementById('college-editor-message');
  let searchTimer;

  async function requestJson(url, options = {}) {
    const response = await fetch(url, {
      ...options,
      headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || `Request failed (${response.status}).`);
    return data;
  }

  function cell(text, className) {
    const element = document.createElement('td');
    element.textContent = text == null || text === '' ? '—' : String(text);
    if (className) element.className = className;
    return element;
  }

  function makeLink(text, href, className) {
    const link = document.createElement('a');
    link.textContent = text;
    link.href = href;
    link.className = className || '';
    return link;
  }

  function renderColleges(colleges) {
    rows.replaceChildren();
    for (const college of colleges) {
      const metrics = college.metrics || {};
      const row = document.createElement('tr');
      const nameCell = cell('');
      const name = document.createElement('strong');
      name.textContent = college.name;
      const verification = document.createElement('small');
      verification.className = 'directory-verification-status';
      verification.textContent = college.verification_status || 'Unverified';
      nameCell.append(name, verification);
      row.append(
        nameCell,
        cell(college.category || 'University/Degree'),
        cell(college.college_id),
        cell(college.address || college.location || `${college.city || ''}, ${college.state || ''}`),
        cell(metrics.buildings ?? 0),
        cell(metrics.floors ?? 0),
        cell(metrics.rooms ?? 0),
        cell(metrics.connected_devices ?? 0),
        cell(metrics.alerts ?? 0),
        cell(metrics.maintenance_status || 'No verified maintenance records'),
      );

      const sourceCell = cell('');
      const sourceText = document.createElement('span');
      sourceText.textContent = college.source || college.data_source || 'Unverified';
      sourceCell.append(sourceText);
      if (college.location_source_url && /^https:\/\//i.test(college.location_source_url)) {
        sourceCell.append(document.createElement('br'), makeLink('View source ↗', college.location_source_url, 'directory-source-link'));
      }
      row.append(sourceCell);

      const actions = cell('', 'directory-row-actions');
      actions.append(makeLink('View Campus', `/bengaluru-map?college_id=${encodeURIComponent(college.id)}`, 'table-action'));
      if (window.BENGALURU_DIRECTORY_ADMIN) {
        actions.append(makeLink('Manage', `/campus/${encodeURIComponent(college.id)}`, 'table-action'));
        const edit = document.createElement('button');
        edit.type = 'button';
        edit.className = 'directory-action-button';
        edit.textContent = 'Edit';
        edit.addEventListener('click', () => openEditor(college));
        const archive = document.createElement('button');
        archive.type = 'button';
        archive.className = 'directory-action-button danger';
        archive.textContent = 'Archive';
        archive.addEventListener('click', async () => {
          if (!window.confirm(`Archive ${college.name} from the active directory?`)) return;
          try {
            await requestJson(`/api/directory/bengaluru-colleges/${encodeURIComponent(college.id)}/archive`, { method: 'POST' });
            await loadColleges();
          } catch (error) {
            status.textContent = error.message;
          }
        });
        actions.append(edit, archive);
      }
      row.append(actions);
      rows.append(row);
    }
  }

  async function loadColleges() {
    status.textContent = 'Loading directory…';
    const query = search.value.trim();
    try {
      const params = new URLSearchParams({ details: '1', q: query });
      if (categoryFilter.value) params.set('category', categoryFilter.value);
      const data = await requestJson(`/api/directory/bengaluru-colleges?${params}`);
      renderColleges(data.results || []);
      total.textContent = data.total ?? 0;
      status.textContent = data.results.length
        ? `${data.results.length} matching record${data.results.length === 1 ? '' : 's'}.`
        : 'No registered colleges match this search.';
    } catch (error) {
      rows.replaceChildren();
      status.textContent = `Unable to load the directory: ${error.message}`;
    }
  }

  function openEditor(college) {
    editorForm.reset();
    editorMessage.textContent = '';
    editor.hidden = false;
    editorForm.elements.campus_id.value = college ? college.id : '';
    document.getElementById('college-editor-title').textContent = college ? 'Edit Bengaluru college' : 'Add Bengaluru college';
    for (const field of ['name', 'category', 'address', 'latitude', 'longitude', 'location_source_url', 'website', 'contact_phone', 'contact_email', 'college_entity_id', 'official_source_url']) {
      editorForm.elements[field].value = college?.[field] ?? '';
    }
    editorForm.elements.verification_status.checked = college?.verification_status === 'Verified';
    toggleVerificationFields();
  }

  function toggleVerificationFields() {
    const visible = editorForm.elements.verification_status.checked;
    document.querySelectorAll('.verification-fields').forEach((field) => {
      field.hidden = !visible;
    });
    editorForm.elements.college_entity_id.required = visible;
    editorForm.elements.official_source_url.required = visible;
  }

  if (search) {
    search.addEventListener('input', () => {
      window.clearTimeout(searchTimer);
      searchTimer = window.setTimeout(loadColleges, 250);
    });
  }
  if (categoryFilter) categoryFilter.addEventListener('change', loadColleges);
  if (syncButton) {
    syncButton.addEventListener('click', async () => {
      syncButton.disabled = true;
      status.textContent = 'Contacting OpenStreetMap…';
      try {
        const result = await requestJson('/api/directory/bengaluru-colleges/sync-osm', { method: 'POST' });
        status.textContent = `OpenStreetMap sync finished: ${result.updated} listed college(s) updated, ${result.skipped_outside_directory || 0} unlisted result(s) not added.`;
        await loadColleges();
      } catch (error) {
        status.textContent = `OpenStreetMap sync failed: ${error.message}`;
      } finally {
        syncButton.disabled = false;
      }
    });
  }
  if (editor) {
    document.getElementById('add-college-button').addEventListener('click', () => openEditor(null));
    editor.querySelectorAll('[data-close-editor]').forEach((button) => {
      button.addEventListener('click', () => { editor.hidden = true; });
    });
    editorForm.elements.verification_status.addEventListener('change', toggleVerificationFields);
    editorForm.addEventListener('submit', async (event) => {
      event.preventDefault();
      editorMessage.textContent = 'Saving college…';
      const form = new FormData(editorForm);
      const payload = Object.fromEntries(form.entries());
      payload.verification_status = editorForm.elements.verification_status.checked ? 'Verified' : 'Unverified';
      try {
        const campusId = editorForm.elements.campus_id.value;
        const url = campusId
          ? `/api/directory/bengaluru-colleges/${encodeURIComponent(campusId)}`
          : '/api/directory/bengaluru-colleges';
        await requestJson(url, { method: campusId ? 'PUT' : 'POST', body: JSON.stringify(payload) });
        editor.hidden = true;
        await loadColleges();
      } catch (error) {
        editorMessage.textContent = error.message;
      }
    });
  }

  loadColleges();
});
