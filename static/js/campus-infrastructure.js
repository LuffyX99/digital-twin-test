document.addEventListener('DOMContentLoaded', () => {
	const editor = document.querySelector('.infrastructure-editor[data-campus-id]');
	if (!editor) return;

	const campusId = Number(editor.dataset.campusId);
	const status = document.getElementById('infrastructure-editor-status');
	const forms = editor.querySelectorAll('[data-infrastructure-form]');
	let infrastructure = { buildings: [], floors: [], rooms: [], equipment: [], campus_facilities: [] };
	const inventory = editor.querySelector('[data-infrastructure-list]');

	async function requestJson(url, options = {}) {
		const response = await fetch(url, {
			...options,
			headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
		});
		const data = await response.json().catch(() => ({}));
		if (!response.ok) throw new Error(data.error || `Request failed (${response.status}).`);
		return data;
	}

	function fillSelect(select, items, label, includeBlank = false) {
		const previous = select.value;
		select.replaceChildren();
		if (includeBlank) {
			const blank = document.createElement('option');
			blank.value = '';
			blank.textContent = 'Not assigned';
			select.append(blank);
		}
		for (const item of items) {
			const option = document.createElement('option');
			option.value = String(item.id);
			option.textContent = label(item);
			select.append(option);
		}
		if (items.some(item => String(item.id) === previous)) select.value = previous;
	}

	function updateParentSelects() {
		const buildings = infrastructure.buildings;
		editor.querySelectorAll('[data-building-select]').forEach(select => {
			fillSelect(select, buildings, building => building.name, select.hasAttribute('data-optional-building'));
		});
		editor.querySelectorAll('[data-floor-select]').forEach(select => {
			const form = select.closest('form');
			const buildingId = Number(form.elements.building_id.value);
			const floors = infrastructure.floors.filter(floor => floor.building_id === buildingId);
			fillSelect(select, floors, floor => floor.name || `Floor ${floor.floor_number}`, true);
		});
		editor.querySelectorAll('[data-room-select]').forEach(select => {
			const form = select.closest('form');
			const buildingId = Number(form.elements.building_id.value);
			const rooms = infrastructure.rooms.filter(room => room.building_id === buildingId);
			fillSelect(select, rooms, room => room.name, true);
		});
	}

	function renderInventory() {
		if (!inventory) return;
		inventory.replaceChildren();
		const groups = [
			['Buildings', infrastructure.buildings, item => `${item.name} · ${item.category || 'Building'}`],
			['Floors', infrastructure.floors, item => `${item.name || 'Information Pending'} · Floor number ${item.floor_number ?? 'Information Pending'} · Building ${item.building_id}`],
			['Rooms', infrastructure.rooms, item => `${item.name} · ${item.room_type || 'Room'} · Building ${item.building_id}`],
			['Equipment', infrastructure.equipment || [], item => `${item.name} · ${item.equipment_type} · ${item.device_id || 'No device ID'}`],
			['Campus facilities', infrastructure.campus_facilities || [], item => `${item.name} · ${item.facility_type}${item.building_id ? ` · Building ${item.building_id}` : ''}`],
		];
		for (const [heading, records, describe] of groups) {
			const section = document.createElement('section');
			const title = document.createElement('h4');
			title.textContent = `${heading} (${records.length})`;
			section.append(title);
			if (!records.length) {
				const empty = document.createElement('p');
				empty.textContent = `No ${heading.toLowerCase()} registered yet.`;
				section.append(empty);
			} else {
				const list = document.createElement('ul');
				for (const record of records) {
					const row = document.createElement('li');
					const detail = document.createElement('span');
					detail.textContent = describe(record);
					const tag = document.createElement('small');
					tag.textContent = record.verification_status || 'Admin Registered';
					row.append(detail, tag);
					list.append(row);
				}
				section.append(list);
			}
			inventory.append(section);
		}
	}

	async function loadInfrastructure() {
		status.textContent = 'Loading registered infrastructure…';
		try {
			infrastructure = await requestJson(`/api/admin/campuses/${campusId}/infrastructure`);
			updateParentSelects();
			renderInventory();
			status.textContent = `${infrastructure.buildings.length} building(s), ${infrastructure.floors.length} floor(s), ${infrastructure.rooms.length} room(s), ${(infrastructure.equipment || []).length} equipment item(s), and ${(infrastructure.campus_facilities || []).length} facility record(s) loaded.`;
		} catch (error) {
			status.textContent = `Unable to load infrastructure: ${error.message}`;
			if (inventory) inventory.textContent = 'Registered records could not be loaded. Check the server and administrator session.';
		}
	}

	for (const select of editor.querySelectorAll('[data-building-select]')) {
		select.addEventListener('change', updateParentSelects);
	}

	for (const form of forms) {
		form.addEventListener('submit', async event => {
			event.preventDefault();
			const kind = form.dataset.infrastructureForm;
			const values = Object.fromEntries(new FormData(form).entries());
			let url;
			if (kind === 'building') {
				url = `/api/admin/campuses/${campusId}/buildings`;
			} else if (kind === 'facility') {
				url = `/api/admin/campuses/${campusId}/facilities`;
			} else if (kind === 'floor') {
				url = `/api/admin/buildings/${encodeURIComponent(values.building_id)}/floors`;
				delete values.building_id;
			} else if (kind === 'room') {
				url = `/api/admin/buildings/${encodeURIComponent(values.building_id)}/rooms`;
				delete values.building_id;
			} else {
				url = `/api/admin/buildings/${encodeURIComponent(values.building_id)}/equipment`;
				delete values.building_id;
			}
			status.textContent = 'Saving record…';
			try {
				const result = await requestJson(url, {
					method: 'POST',
					body: JSON.stringify(values),
				});
				const record = result.building || result.campus_facility || result.floor || result.room || result.equipment;
				status.textContent = `Saved ${kind} record ${record.id}. It is marked Admin Registered and is not independently verified.`;
				form.reset();
				await loadInfrastructure();
				window.dispatchEvent(new CustomEvent('campus-infrastructure-updated', {
					detail: { campusId },
				}));
			} catch (error) {
				status.textContent = `Unable to save ${kind}: ${error.message}`;
			}
		});
	}

	loadInfrastructure();
});
