(() => {
  const root = document.getElementById('import-college-rows');
  if (!root) return;

  const state = { inventory: null, batchId: '', batch: null, selected: null, dryRunHash: '' };
  const byId = id => document.getElementById(id);
  const escapeText = value => String(value ?? '');
  const status = (id, message, bad = false) => {
    const target = byId(id);
    target.textContent = message;
    target.classList.toggle('error', bad);
  };
  const empty = (target, message) => {
    target.replaceChildren();
    const note = document.createElement('p');
    note.className = 'import-empty';
    note.textContent = message;
    target.append(note);
  };
  async function api(path, options = {}) {
    const response = await fetch(path, {
      credentials: 'same-origin',
      headers: { ...(options.body ? { 'Content-Type': 'application/json' } : {}), ...(options.headers || {}) },
      ...options,
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(payload.error || `Request failed (${response.status}).`);
    return payload;
  }
  const batchPath = suffix => `/api/admin/infrastructure-import/batches/${encodeURIComponent(state.batchId)}${suffix}`;

  function countMarkup(real, demo, kind) {
    const wrapper = document.createElement('span');
    wrapper.className = 'import-record-count';
    wrapper.textContent = real
      ? `${real} Registered`
      : kind === 'floors' ? 'Information Pending' : 'Not Registered';
    if (demo) {
      const secondary = document.createElement('small');
      secondary.className = 'import-record-count';
      secondary.textContent = `${demo} demo`;
      wrapper.append(secondary);
    }
    return wrapper;
  }

  function renderColleges() {
    root.replaceChildren();
    for (const college of state.inventory.colleges) {
      const tr = document.createElement('tr');
      const selectCell = document.createElement('td');
      const checkbox = document.createElement('input');
      checkbox.type = 'checkbox';
      checkbox.className = 'import-college-checkbox';
      checkbox.value = college.directory_id;
      checkbox.setAttribute('aria-label', `Select ${college.name}`);
      selectCell.append(checkbox);
      tr.append(selectCell);

      const nameCell = document.createElement('td');
      const name = document.createElement('span');
      name.className = 'import-college-name';
      name.textContent = college.name || 'Information Pending';
      nameCell.append(name);
      if (college.campus_name && college.campus_name !== college.name) {
        const campusName = document.createElement('small');
        campusName.className = 'import-record-count';
        campusName.textContent = `MongoDB campus: ${college.campus_name}`;
        nameCell.append(campusName);
      }
      tr.append(nameCell);
      const campusCell = document.createElement('td');
      campusCell.textContent = college.campus_id ?? 'Not linked';
      tr.append(campusCell);
      const identityCell = document.createElement('td');
      const identity = document.createElement('span');
      identity.className = `import-state ${college.campus_identity_status === 'Verified' ? 'good' : 'bad'}`;
      identity.textContent = college.campus_identity_status || 'Information Pending';
      identityCell.append(identity);
      tr.append(identityCell);
      for (const key of ['buildings', 'floors', 'rooms', 'equipment']) {
        const cell = document.createElement('td');
        cell.append(countMarkup(college.existing[key], college.existing[`demo_${key}`], key));
        tr.append(cell);
      }
      const researchCell = document.createElement('td');
      const research = state.batch?.colleges.find(row => row.directory_id === college.directory_id);
      const pill = document.createElement('span');
      pill.className = 'import-state';
      pill.textContent = research?.state || 'Not started';
      researchCell.append(pill);
      tr.append(researchCell);
      tr.addEventListener('click', event => {
        if (event.target === checkbox) return;
        checkbox.checked = !checkbox.checked;
        selectCollege(college.directory_id);
      });
      checkbox.addEventListener('change', () => selectCollege(college.directory_id));
      root.append(tr);
    }
    byId('summary-colleges').textContent = state.inventory.snapshot.observed_count;
    byId('summary-snapshot').textContent = state.inventory.snapshot.sha256.slice(0, 12);
    byId('summary-batches').textContent = state.inventory.batches.length;
    byId('summary-sources').textContent = state.inventory.data_sources_count;
    renderBatchOptions();
    byId('discover-selected').disabled = !state.batchId;
    status('import-batch-status', `Read ${state.inventory.snapshot.observed_count} directory entries from MongoDB at ${state.inventory.snapshot.generated_at}. Snapshot ${state.inventory.snapshot.sha256.slice(0, 16)}.`);
  }

  function renderBatchOptions() {
    const select = byId('import-batch-select');
    select.replaceChildren(new Option('Select a saved batch', ''));
    for (const batch of state.inventory.batches) {
      select.add(new Option(`${batch.batch_id} · ${batch.batch_state} · ${batch.college_count} colleges`, batch.batch_id));
    }
    select.value = state.batchId;
  }

  function selectedDirectoryIds() {
    return [...document.querySelectorAll('.import-college-checkbox:checked')].map(item => Number(item.value));
  }

  async function selectCollege(directoryId) {
    state.selected = state.inventory.colleges.find(item => item.directory_id === Number(directoryId)) || null;
    byId('import-workspace').hidden = !state.selected;
    if (!state.selected) return;
    byId('selected-college-name').textContent = state.selected.name;
    byId('selected-college-identity').textContent = `Directory ID ${state.selected.directory_id} · linked campus ID ${state.selected.campus_id ?? 'Not Registered'} · ${state.selected.campus_name || 'Campus information pending'}`;
    renderSelectedCollege();
    if (state.batchId) await loadBatch();
  }

  function renderSelectedCollege() {
    if (!state.selected) return;
    const item = state.batch?.colleges.find(row => row.directory_id === state.selected.directory_id);
    const resolution = item?.identity_resolution;
    const badge = byId('selected-identity-status');
    badge.textContent = resolution?.decision === 'confirmed_for_research'
      ? `Research identity confirmed by ${resolution.reviewer_identity}`
      : resolution?.decision === 'rejected' || resolution?.decision === 'needs_clarification'
        ? 'Needs clarification' : 'Identity review required';
    badge.className = `status-tag ${resolution?.decision === 'confirmed_for_research' ? 'good' : 'warning'}`;
    byId('identity-review-form').hidden = resolution?.decision === 'confirmed_for_research';
    renderSources(item);
    renderSuggestions(item?.source_discovery);
    renderCandidates();
  }

  function renderSuggestions(discovery) {
    const target = byId('source-suggestions');
    target.replaceChildren();
    if (!discovery) {
      status('source-discovery-status', 'No discovery run for this college.');
      return;
    }
    status('source-discovery-status', `${discovery.status === 'completed' ? 'Discovery completed' : 'Collection Failed'} · ${discovery.discovered_at} · ${discovery.results.length} possible institution match(es). Wikidata leads are not official-site verification.`);
    if (!discovery.results.length) empty(target, 'No website claims were returned. This does not mean the college has no official website.');
    for (const result of discovery.results) {
      const card = document.createElement('article');
      card.className = 'source-suggestion';
      const name = document.createElement('strong');
      name.textContent = `${result.name} · ${result.entity_id}`;
      card.append(name);
      if (result.description) {
        const description = document.createElement('p');
        description.textContent = result.description;
        card.append(description);
      }
      const secondary = document.createElement('p');
      secondary.className = 'source-warning';
      secondary.textContent = 'Wikidata lead · identity and domain not verified';
      card.append(secondary);
      const entity = document.createElement('a');
      entity.className = 'import-link';
      entity.href = result.directory_url;
      entity.target = '_blank';
      entity.rel = 'noopener noreferrer';
      entity.textContent = result.directory_url;
      card.append(entity);
      for (const url of result.official_websites || []) {
        const link = document.createElement('a');
        link.className = 'import-link';
        link.href = url;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        link.textContent = url;
        card.append(link);
        const choose = document.createElement('button');
        choose.type = 'button';
        choose.className = 'secondary-button';
        choose.textContent = 'Use as an unverified source lead';
        choose.addEventListener('click', () => {
          byId('register-source-form').elements.source_url.value = url;
          byId('register-source-form').scrollIntoView({ behavior: 'smooth', block: 'center' });
        });
        card.append(choose);
      }
      target.append(card);
    }
  }

  function renderSources(college) {
    const target = byId('registered-sources');
    target.replaceChildren();
    const sources = college?.sources || [];
    const identityConfirmed = college?.identity_resolution?.decision === 'confirmed_for_research';
    if (!sources.length) {
      empty(target, identityConfirmed
        ? 'No source registered in this batch. Check the domain before submitting its HTTPS URL.'
        : 'No source registered in this batch. Confirm the campus identity before registering a source.');
      byId('register-source-form').hidden = !identityConfirmed;
      return;
    }
    byId('register-source-form').hidden = false;
    for (const source of sources) {
      const card = document.createElement('article');
      card.className = 'registered-source';
      const domainReview = source.domain_review;
      const domainVerified = domainReview?.decision === 'verified_official';
      const title = document.createElement('strong');
      title.textContent = `${source.source_type_claim} · ${source.retrieval_status} · ${source.source_status}`;
      card.append(title);
      const link = document.createElement('a');
      link.href = source.source_url;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      link.textContent = source.source_url;
      card.append(link);
      const provenance = document.createElement('p');
      provenance.className = 'source-warning';
      provenance.textContent = domainVerified
        ? `Official domain reviewed by ${domainReview.reviewer_identity} on ${domainReview.reviewed_at}. Evidence: ${domainReview.evidence_checked.join(', ')}`
        : domainReview?.decision === 'rejected'
          ? `Domain rejected by ${domainReview.reviewer_identity}. Collection is blocked.`
          : 'Domain ownership is unverified. Wikidata and other discovery leads are not evidence.';
      card.append(provenance);
      if (!domainVerified) {
        const reviewForm = document.createElement('form');
        reviewForm.className = 'source-domain-review-form';
        const evidenceLabel = document.createElement('label');
        evidenceLabel.textContent = 'Official pages/documents checked (HTTPS URL per line)';
        const evidence = document.createElement('textarea');
        evidence.name = 'evidence_checked';
        evidence.required = true;
        evidence.rows = 2;
        evidenceLabel.append(evidence);
        reviewForm.append(evidenceLabel);
        const noteLabel = document.createElement('label');
        noteLabel.textContent = 'Domain ownership review notes';
        const note = document.createElement('textarea');
        note.name = 'review_note';
        note.required = true;
        note.rows = 2;
        noteLabel.append(note);
        reviewForm.append(noteLabel);
        const attestLabel = document.createElement('label');
        attestLabel.className = 'independent-attestation';
        const attest = document.createElement('input');
        attest.type = 'checkbox';
        attest.name = 'domain_control_attested';
        attest.required = true;
        attestLabel.append(attest, document.createTextNode(' I checked that this domain is controlled by the selected college using official college material.'));
        reviewForm.append(attestLabel);
        const actions = document.createElement('div');
        actions.className = 'import-actions';
        const verify = document.createElement('button');
        verify.type = 'submit';
        verify.className = 'primary-button';
        verify.textContent = 'Verify official domain';
        const reject = document.createElement('button');
        reject.type = 'button';
        reject.className = 'secondary-button';
        reject.textContent = 'Reject this domain';
        reject.addEventListener('click', () => reviewSourceDomain(source, reviewForm, 'rejected'));
        actions.append(verify, reject);
        reviewForm.append(actions);
        reviewForm.addEventListener('submit', event => {
          event.preventDefault();
          reviewSourceDomain(source, reviewForm, 'verified_official');
        });
        card.append(reviewForm);
      }
      const collect = document.createElement('button');
      collect.type = 'button';
      collect.className = 'secondary-button';
      collect.textContent = domainVerified
        ? source.content_sha256 ? 'Retry / reuse source' : 'Collect source document'
        : 'Verify domain before collection';
      collect.disabled = !domainVerified;
      collect.addEventListener('click', () => collectSource(source.source_id, collect));
      card.append(collect);
      target.append(card);
    }
  }

  async function reviewSourceDomain(source, form, decision) {
    if (!state.batchId || !state.selected) return;
    const data = new FormData(form);
    const evidence = String(data.get('evidence_checked') || '').split(/\r?\n/).map(value => value.trim()).filter(Boolean);
    try {
      await api(batchPath(`/colleges/${state.selected.directory_id}/sources/${encodeURIComponent(source.source_id)}/review`), {
        method: 'POST',
        body: JSON.stringify({
          decision,
          evidence_checked: evidence,
          review_note: data.get('review_note'),
          domain_control_attested: data.get('domain_control_attested') === 'on',
        }),
      });
      status('source-discovery-status', decision === 'verified_official'
        ? 'Official domain review saved. Source collection is now enabled for this reviewed domain.'
        : 'Domain rejection saved. Collection and import are blocked for this source.');
      await loadBatch();
    } catch (error) {
      status('source-discovery-status', error.message, true);
    }
  }

  async function loadBatch() {
    if (!state.batchId) return;
    state.batch = await api(batchPath(''));
    renderBatchOptions();
    renderColleges();
    if (state.selected) renderSelectedCollege();
  }

  async function collectSource(sourceId, button) {
    button.disabled = true;
    status('source-discovery-status', 'Checking robots policy and collecting the registered public document…');
    try {
      const result = await api(batchPath(`/colleges/${state.selected.directory_id}/sources/${encodeURIComponent(sourceId)}/collect`), { method: 'POST' });
      const warningText = (result.warnings || []).map(item => item.message).filter(Boolean).join(' ');
      const failureText = (result.errors || []).map(item => item.message).filter(Boolean).join(' ');
      status('source-discovery-status', `${result.collection_status} · ${result.content_type || 'type unavailable'} · SHA-256 ${result.content_sha256 || 'unavailable'} · ${result.collection_date || 'collection date unavailable'}. Extraction ${result.extraction_status}.${warningText ? ` ${warningText}` : ''}${failureText ? ` ${failureText}` : ''}`,
        result.collection_status === 'Collection Failed' || result.extraction_status === 'failed');
      await loadBatch();
    } catch (error) {
      status('source-discovery-status', `Collection Failed · ${error.message}`, true);
    } finally {
      button.disabled = false;
    }
  }

  async function renderCandidates() {
    const target = byId('candidate-observations');
    target.replaceChildren();
    if (!state.batchId || !state.selected) {
      status('candidate-status', 'No extracted observations.');
      return;
    }
    try {
      const result = await api(batchPath(`/colleges/${state.selected.directory_id}/candidates`));
      const rows = result.candidates || [];
      const reviews = result.reviews || {};
      const approvedCount = Object.values(reviews).filter(review => review.decision === 'approved_for_import').length;
      byId('run-import-dry-run').disabled = approvedCount === 0;
      status('candidate-status', rows.length ? `${rows.length} source-backed observation(s); ${approvedCount} explicitly approved for import. Unreviewed observations remain pending.` : 'No candidate observations have been normalized for this college.');
      if (approvedCount === 0) {
        state.dryRunHash = '';
        byId('import-save-controls').hidden = true;
        status('import-review-status', 'No approved records are staged.');
      }
      if (!rows.length) return;
      for (const candidate of rows) {
        const card = document.createElement('article');
        card.className = 'candidate-observation';
        const title = document.createElement('strong');
        const review = reviews[candidate.candidate_ref];
        const workflowStatus = review?.decision === 'approved_for_import' ? 'Verified by Administrator'
          : review?.decision === 'information_pending' ? 'Information Pending'
            : review?.decision === 'rejected' ? 'Rejected'
              : 'Pending Review';
        title.textContent = `${candidate.record_type} · ${workflowStatus} · ${candidate.candidate_ref}`;
        card.append(title);
        const wording = document.createElement('p');
        wording.className = 'candidate-wording';
        wording.textContent = candidate.source_wording;
        card.append(wording);
        const provenance = document.createElement('p');
        provenance.className = 'candidate-provenance';
        const locator = candidate.provenance?.source_locator || {};
        provenance.textContent = `${candidate.provenance?.source_url || 'Source URL unavailable'} · ${locator.section || (locator.page ? `Page ${locator.page}` : 'Location pending')} · Retrieved ${candidate.provenance?.extraction_timestamp || 'date unavailable'} · SHA-256 ${candidate.provenance?.document_sha256 || 'unavailable'}`;
        card.append(provenance);
        if (candidate.uncertainty_or_conflict_notes?.length) {
          const notes = document.createElement('p');
          notes.textContent = candidate.uncertainty_or_conflict_notes.join(' ');
          card.append(notes);
        }
        const details = document.createElement('details');
        details.className = 'candidate-review-details';
        const summary = document.createElement('summary');
        summary.textContent = review?.decision === 'approved_for_import' ? 'View or revise human import review' : 'Review this observation';
        details.append(summary);
        const reviewForm = document.createElement('form');
        reviewForm.className = 'candidate-review-form';
        const typeLabel = document.createElement('label');
        typeLabel.textContent = 'MongoDB record type';
        const typeSelect = document.createElement('select');
        typeSelect.name = 'record_type';
        typeSelect.required = true;
        typeSelect.add(new Option('Choose a supported record type', ''));
        for (const type of ['building', 'floor', 'room', 'equipment']) typeSelect.add(new Option(type, type));
        const previousRecord = review?.approved_record;
        typeSelect.value = previousRecord?.record_type || (['building', 'floor', 'room', 'equipment'].includes(candidate.record_type) ? candidate.record_type : '');
        typeLabel.append(typeSelect);
        reviewForm.append(typeLabel);
        const fieldsHost = document.createElement('div');
        fieldsHost.className = 'candidate-import-fields';
        reviewForm.append(fieldsHost);
        const fieldDefinitions = {
          building: [['name', 'Building name', true], ['category', 'Building category', true], ['confidence', 'Evidence confidence from 0 to 1 (if available)', false]],
          floor: [['building_ref', 'Approved building candidate reference', false], ['building_id', 'Existing Verified building ID', false], ['floor_number', 'Explicit floor number', true], ['name', 'Floor name', true], ['confidence', 'Evidence confidence from 0 to 1 (if available)', false]],
          room: [['building_ref', 'Approved building candidate reference', false], ['building_id', 'Existing Verified building ID', false], ['floor_ref', 'Approved floor candidate reference', false], ['floor_id', 'Existing Verified floor ID', false], ['room_number', 'Room number', true], ['name', 'Room or laboratory name', true], ['room_type', 'Room type', true], ['type', 'Normalized room type (if source-backed)', false], ['department', 'Department (if sourced)', false], ['capacity', 'Capacity (if sourced)', false], ['confidence', 'Evidence confidence from 0 to 1 (if available)', false]],
          equipment: [['building_ref', 'Approved building candidate reference', false], ['building_id', 'Existing Verified building ID', false], ['floor_ref', 'Approved floor candidate reference', false], ['floor_id', 'Existing Verified floor ID', false], ['room_ref', 'Approved room candidate reference', false], ['room_id', 'Existing Verified room ID', false], ['name', 'Equipment name', true], ['equipment_type', 'Equipment type', true], ['quantity', 'Source-stated quantity (if available)', false], ['source_record_id', 'Source-assigned asset ID (if present)', false], ['confidence', 'Evidence confidence from 0 to 1 (if available)', false]],
        };
        const direct = candidate.structured_observation || {};
        function renderRecordFields() {
          fieldsHost.replaceChildren();
          const selectedType = typeSelect.value;
          for (const [field, labelText, required] of fieldDefinitions[selectedType] || []) {
            const label = document.createElement('label');
            label.textContent = labelText;
            const input = field === 'type' ? document.createElement('select') : document.createElement('input');
            input.name = field;
            if (field === 'type') {
              input.add(new Option('Not supplied', ''));
              for (const value of ['classroom', 'lab', 'seminar_hall', 'study_room', 'other']) input.add(new Option(value, value));
            } else {
              input.type = field === 'confidence' ? 'number' : 'text';
              if (field === 'confidence') {
                input.min = '0';
                input.max = '1';
                input.step = 'any';
              }
              if (field === 'quantity') {
                input.min = '1';
                input.step = '1';
              }
            }
            input.required = required;
            input.autocomplete = 'off';
            input.value = previousRecord?.fields?.[field] ?? direct[field] ?? '';
            input.placeholder = field.endsWith('_ref') ? 'Only when the source explicitly supports this parent relationship' : '';
            label.append(input);
            fieldsHost.append(label);
          }
          const parentNote = document.createElement('p');
          parentNote.className = 'source-warning';
          parentNote.textContent = 'Resolve every parent from source evidence or an existing Verified record on this campus. Do not infer a parent from a room code, name similarity, or layout.';
          fieldsHost.append(parentNote);
        }
        typeSelect.addEventListener('change', renderRecordFields);
        renderRecordFields();
        const methodLabel = document.createElement('label');
        methodLabel.textContent = 'Verification method';
        const method = document.createElement('select');
        method.name = 'verification_method';
        method.required = true;
        method.add(new Option('Choose after reviewing the source', ''));
        method.add(new Option('Official documentation', 'official_documentation'));
        method.add(new Option('Campus verified', 'campus_verified'));
        method.value = review?.verification_method || '';
        methodLabel.append(method);
        reviewForm.append(methodLabel);
        const noteLabel = document.createElement('label');
        noteLabel.textContent = 'Review note (what was checked and why it supports this exact record)';
        const note = document.createElement('textarea');
        note.name = 'review_note';
        note.required = true;
        note.value = review?.review_note || '';
        noteLabel.append(note);
        reviewForm.append(noteLabel);
        const independentLabel = document.createElement('label');
        independentLabel.className = 'independent-attestation';
        const independent = document.createElement('input');
        independent.type = 'checkbox';
        independent.name = 'reviewer_independent';
        independent.required = true;
        independent.checked = review?.reviewer_independent === true;
        independentLabel.append(independent, document.createTextNode(' I reviewed the cited evidence independently and have authority to approve this record as Verified.'));
        reviewForm.append(independentLabel);
        const reviewActions = document.createElement('div');
        reviewActions.className = 'import-actions';
        const approve = document.createElement('button');
        approve.type = 'submit';
        approve.className = 'primary-button';
        approve.textContent = 'Approve this record for import';
        const pending = document.createElement('button');
        pending.type = 'button';
        pending.className = 'secondary-button';
        pending.textContent = 'Mark Information Pending';
        pending.addEventListener('click', () => saveCandidateReview(candidate, { decision: 'information_pending', review_note: note.value || 'Required source detail or parent relationship is unavailable.' }));
        const reject = document.createElement('button');
        reject.type = 'button';
        reject.className = 'secondary-button';
        reject.textContent = 'Reject candidate';
        reject.addEventListener('click', () => saveCandidateReview(candidate, { decision: 'rejected', review_note: note.value || 'Candidate does not represent supported importable infrastructure.' }));
        reviewActions.append(approve, pending, reject);
        reviewForm.append(reviewActions);
        reviewForm.addEventListener('submit', event => {
          event.preventDefault();
          const formData = new FormData(reviewForm);
          const fields = {};
          for (const [field] of fieldDefinitions[typeSelect.value] || []) {
            const value = String(formData.get(field) ?? '').trim();
            if (value !== '') fields[field] = ['confidence', 'quantity'].includes(field) ? Number(value) : value;
          }
          saveCandidateReview(candidate, {
            decision: 'approved_for_import',
            review_note: formData.get('review_note'),
            reviewer_independent: formData.get('reviewer_independent') === 'on',
            verification_method: formData.get('verification_method'),
            approved_record: { record_type: typeSelect.value, fields },
          });
        });
        details.append(reviewForm);
        card.append(details);
        target.append(card);
      }
    } catch (error) {
      status('candidate-status', error.message, true);
    }
  }

  async function saveCandidateReview(candidate, review) {
    if (!state.batchId || !state.selected) return;
    try {
      await api(batchPath(`/colleges/${state.selected.directory_id}/candidates/${encodeURIComponent(candidate.candidate_ref)}/review`), {
        method: 'POST', body: JSON.stringify(review),
      });
      state.dryRunHash = '';
      byId('import-save-controls').hidden = true;
      status('import-review-status', 'Candidate decision saved to append-only review history.');
      await loadBatch();
    } catch (error) {
      status('import-review-status', error.message, true);
    }
  }

  byId('create-import-batch').addEventListener('click', async event => {
    const button = event.currentTarget;
    button.disabled = true;
    status('import-batch-status', 'Capturing a fresh read-only MongoDB directory snapshot…');
    try {
      const result = await api('/api/admin/infrastructure-import/batches', { method: 'POST', body: '{}' });
      state.batchId = result.batch_id;
      await loadInventory();
      await loadBatch();
      status('import-batch-status', `Created ${result.batch_id} from ${result.college_count} MongoDB directory entries.`);
    } catch (error) {
      status('import-batch-status', error.message, true);
    } finally {
      button.disabled = false;
    }
  });

  byId('import-batch-select').addEventListener('change', async event => {
    state.batchId = event.target.value;
    state.batch = null;
    if (state.batchId) await loadBatch();
    else renderColleges();
  });

  byId('select-all-colleges').addEventListener('change', event => {
    document.querySelectorAll('.import-college-checkbox').forEach(checkbox => { checkbox.checked = event.target.checked; });
  });

  byId('discover-selected').addEventListener('click', async event => {
    const ids = selectedDirectoryIds();
    if (!ids.length || !state.batchId) return;
    event.currentTarget.disabled = true;
    let completed = 0;
    for (const id of ids) {
      const college = state.inventory.colleges.find(item => item.directory_id === id);
      status('import-batch-status', `Finding public source leads (${completed + 1}/${ids.length}): ${college.name}…`);
      try {
        await api(batchPath(`/colleges/${id}/discover`), { method: 'POST', body: '{}' });
      } catch (error) {
        status('import-batch-status', `${college.name}: ${error.message}`, true);
      }
      completed += 1;
      if (state.selected?.directory_id === id) await loadBatch();
    }
    await loadBatch();
    status('import-batch-status', `Source lead discovery finished for ${completed} selected college(s). Leads remain unverified.`);
    event.currentTarget.disabled = false;
  });

  byId('discover-one').addEventListener('click', async event => {
    if (!state.selected || !state.batchId) return;
    event.currentTarget.disabled = true;
    status('source-discovery-status', 'Searching Wikidata for possible institution matches…');
    try {
      await api(batchPath(`/colleges/${state.selected.directory_id}/discover`), { method: 'POST', body: '{}' });
      await loadBatch();
    } catch (error) {
      status('source-discovery-status', `Collection Failed · ${error.message}`, true);
    } finally {
      event.currentTarget.disabled = false;
    }
  });

  byId('identity-review-form').addEventListener('submit', async event => {
    event.preventDefault();
    if (!state.selected || !state.batchId) return;
    const data = new FormData(event.currentTarget);
    const evidence = String(data.get('evidence_checked') || '').split(/\r?\n/).map(value => value.trim()).filter(Boolean);
    try {
      await api(batchPath(`/colleges/${state.selected.directory_id}/identity-review`), {
        method: 'POST',
        body: JSON.stringify({ decision: 'confirmed_for_research', evidence_checked: evidence, notes: data.get('notes') }),
      });
      await loadBatch();
    } catch (error) {
      status('import-batch-status', error.message, true);
    }
  });

  byId('reject-identity').addEventListener('click', async () => {
    if (!state.selected || !state.batchId) return;
    const notes = byId('identity-review-form').elements.notes.value.trim();
    const evidence = byId('identity-review-form').elements.evidence_checked.value.split(/\r?\n/).map(value => value.trim()).filter(Boolean);
    try {
      await api(batchPath(`/colleges/${state.selected.directory_id}/identity-review`), {
        method: 'POST', body: JSON.stringify({ decision: 'needs_clarification', evidence_checked: evidence, notes: notes || 'The campus identity remains unresolved.' }),
      });
      await loadBatch();
    } catch (error) {
      status('import-batch-status', error.message, true);
    }
  });

  byId('register-source-form').addEventListener('submit', async event => {
    event.preventDefault();
    if (!state.selected || !state.batchId) return;
    const data = new FormData(event.currentTarget);
    try {
      await api(batchPath(`/colleges/${state.selected.directory_id}/sources`), {
        method: 'POST', body: JSON.stringify({ source_url: data.get('source_url'), source_type_claim: data.get('source_type_claim') }),
      });
      event.currentTarget.reset();
      await loadBatch();
    } catch (error) {
      status('source-discovery-status', error.message, true);
    }
  });

  byId('normalize-candidates').addEventListener('click', async event => {
    if (!state.batchId) return;
    event.currentTarget.disabled = true;
    status('candidate-status', 'Normalizing cached source observations…');
    try {
      await api(batchPath('/normalize'), { method: 'POST', body: '{}' });
      await loadBatch();
    } catch (error) {
      status('candidate-status', error.message, true);
    } finally {
      event.currentTarget.disabled = false;
    }
  });

  byId('run-import-dry-run').addEventListener('click', async event => {
    if (!state.batchId || !state.selected) return;
    event.currentTarget.disabled = true;
    state.dryRunHash = '';
    byId('import-save-controls').hidden = true;
    status('import-review-status', 'Running the existing one-campus importer in read-only mode…');
    try {
      const report = await api(batchPath(`/colleges/${state.selected.directory_id}/dry-run`), { method: 'POST', body: '{}' });
      const summary = report.summary || {};
      const passed = summary.failed === 0 && summary.would_insert > 0;
      status('import-review-status', `Dry-run: ${summary.would_insert || 0} would insert, ${summary.skipped || 0} existing records left unchanged, ${summary.failed || 0} failed. Duplicate-protection indexes ${report.index_readiness ? 'ready' : 'not ready'}.` + (passed ? ' Review each row, then use the campus-scoped save confirmation.' : ' Resolve failures or source/campus gates before apply.'), !passed);
      if (passed && report.index_readiness) {
        state.dryRunHash = report.package_sha256;
        byId('import-confirmation').placeholder = `IMPORT ${state.selected.campus_id}`;
        byId('import-save-controls').hidden = false;
      }
      const failures = (report.records || []).filter(item => item.status === 'failed');
      if (failures.length) {
        const list = document.createElement('div');
        list.className = 'candidate-observation-list';
        for (const failure of failures) {
          const row = document.createElement('p');
          row.className = 'import-empty';
          row.textContent = `Record ${failure.row ?? 'batch'}: ${failure.message}`;
          list.append(row);
        }
        byId('candidate-observations').append(list);
      }
    } catch (error) {
      status('import-review-status', error.message, true);
    } finally {
      event.currentTarget.disabled = false;
    }
  });

  byId('save-imported-records').addEventListener('click', async event => {
    if (!state.batchId || !state.selected || !state.dryRunHash) return;
    const confirmation = byId('import-confirmation').value.trim();
    if (confirmation !== `IMPORT ${state.selected.campus_id}`) {
      status('import-review-status', `Type IMPORT ${state.selected.campus_id} exactly to confirm this one-campus MongoDB import.`, true);
      return;
    }
    if (!window.confirm(`Save the reviewed records for ${state.selected.name} (campus ${state.selected.campus_id})? This will only add approved records and leave matching existing documents unchanged.`)) return;
    event.currentTarget.disabled = true;
    status('import-review-status', 'Rechecking the reviewed package and writing approved records to MongoDB…');
    try {
      const report = await api(batchPath(`/colleges/${state.selected.directory_id}/apply`), {
        method: 'POST',
        body: JSON.stringify({ package_sha256: state.dryRunHash, confirmation }),
      });
      const summary = report.summary || {};
      state.dryRunHash = '';
      byId('import-save-controls').hidden = true;
      byId('import-confirmation').value = '';
      status('import-review-status', `Import state: ${report.apply_state}. Inserted ${summary.inserted || 0}, skipped ${summary.skipped || 0}, failed ${summary.failed || 0}. Source tracking records pending review: ${(report.data_source_write_errors || []).length ? 'some writes failed' : 'saved'}.`);
      await loadInventory();
      await loadBatch();
    } catch (error) {
      status('import-review-status', error.message, true);
    } finally {
      event.currentTarget.disabled = false;
    }
  });

  async function loadInventory() {
    state.inventory = await api('/api/admin/infrastructure-import/colleges');
    renderColleges();
  }

  loadInventory().then(async () => {
    if (state.batchId) await loadBatch();
  }).catch(error => {
    root.replaceChildren();
    const row = document.createElement('tr');
    const cell = document.createElement('td');
    cell.colSpan = 9;
    cell.className = 'muted';
    cell.textContent = error.message;
    row.append(cell);
    root.append(row);
    status('import-batch-status', error.message, true);
  });
})();
