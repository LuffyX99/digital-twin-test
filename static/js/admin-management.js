function managementCell(row, value) {
	const cell = document.createElement('td');
	cell.textContent = value === null || value === undefined || value === '' ? '—' : String(value);
	row.append(cell);
	return cell;
}

async function managementRequest(url, options = {}) {
	const response = await fetch(url, {
		...options,
		headers: {
			...(options.body ? {'Content-Type': 'application/json'} : {}),
			...(options.headers || {}),
		},
	});
	const result = await response.json().catch(() => ({}));
	if (!response.ok) throw new Error(result.error || `Request failed (${response.status}).`);
	return result;
}

function showManagementMessage(message, isError = false) {
	const element = document.getElementById('management-message');
	if (!element) return;
	element.textContent = message;
	element.classList.toggle('error-feedback', isError);
}

function renderInventoryOptions(data) {
	const buildingNames = new Map(data.buildings.map(item => [item.id, item.name]));
	const floorNames = new Map(data.floors.map(item => [item.id, item.name]));
	const roomNames = new Map(data.rooms.map(item => [item.id, item.name]));
	document.querySelectorAll('[data-building-options]').forEach(select => {
		const current = select.value;
		const placeholder = select.required ? 'Choose a building' : 'All buildings';
		select.replaceChildren(new Option(placeholder, ''));
		data.buildings.forEach(item => select.add(new Option(item.name, item.id)));
		if (Array.from(select.options).some(option => option.value === current)) select.value = current;
	});
	const updateDependentOptions = () => {
		const selectedBuilding = document.querySelector('[data-building-options]')?.value || '';
		document.querySelectorAll('[data-floor-options]').forEach(select => {
			const current = select.value;
			select.replaceChildren(new Option('No floor assigned', ''));
			data.floors.filter(item => !selectedBuilding || String(item.building_id) === selectedBuilding)
				.forEach(item => select.add(new Option(`${item.name} · Floor ${item.floor_number}`, item.id)));
			if (Array.from(select.options).some(option => option.value === current)) select.value = current;
		});
		document.querySelectorAll('[data-room-options]').forEach(select => {
			const current = select.value;
			select.replaceChildren(new Option('No room assigned', ''));
			data.rooms.filter(item => !selectedBuilding || String(item.building_id) === selectedBuilding)
				.forEach(item => select.add(new Option(`${item.name} · ${buildingNames.get(item.building_id) || 'Building'}`, item.id)));
			if (Array.from(select.options).some(option => option.value === current)) select.value = current;
		});
	};
	document.querySelectorAll('[data-building-options]').forEach(select => {
		select.onchange = updateDependentOptions;
	});
	updateDependentOptions();
	return {buildingNames, floorNames, roomNames};
}

function renderBuildings(data, maps) {
	const body = document.getElementById('management-buildings');
	if (!body) return;
	body.replaceChildren();
	data.buildings.forEach(item => {
		const row = document.createElement('tr');
		managementCell(row, item.name);
		managementCell(row, item.category || 'Information Pending');
		managementCell(row, `${item.registration_status || 'Partially Registered'} · ${item.verification_status || 'Admin Registered'}`);
		const actions = document.createElement('td');
		actions.dataset.actionCell = 'true';
		const edit = document.createElement('button');
		edit.type = 'button';
		edit.className = 'table-action';
		edit.textContent = 'Edit';
		edit.addEventListener('click', async () => {
			const name = window.prompt('Building name', item.name);
			if (name === null) return;
			const category = window.prompt('Building category (leave blank when unavailable)', item.category || '');
			if (category === null) return;
			try {
				await managementRequest(`/api/admin/buildings/${item.id}`, {
					method: 'PUT',
					body: JSON.stringify({name, category}),
				});
				await loadAdminManagement();
			} catch (error) {
				showManagementMessage(error.message, true);
			}
		});
		actions.append(edit);
		const remove = document.createElement('button');
		remove.type = 'button';
		remove.className = 'table-action danger-action';
		remove.textContent = 'Delete';
		remove.addEventListener('click', async () => {
			if (!window.confirm(`Delete ${item.name}? The building must not have linked floors, rooms or devices.`)) return;
			try {
				await managementRequest(`/api/admin/buildings/${item.id}`, {method: 'DELETE'});
				await loadAdminManagement();
			} catch (error) {
				showManagementMessage(error.message, true);
			}
		});
		actions.append(remove);
		row.append(actions);
		body.append(row);
	});
	if (!data.buildings.length) body.append(managementEmptyRow(4, 'No registered buildings for this campus.'));

	const floorsBody = document.getElementById('management-floors');
	if (!floorsBody) return;
	floorsBody.replaceChildren();
	data.floors.forEach(item => {
		const row = document.createElement('tr');
		managementCell(row, maps.buildingNames.get(item.building_id));
		managementCell(row, item.floor_number);
		managementCell(row, item.name || 'Information Pending');
		const actions = document.createElement('td');
		actions.dataset.actionCell = 'true';
		const edit = document.createElement('button');
		edit.type = 'button';
		edit.className = 'table-action';
		edit.textContent = 'Edit';
		edit.addEventListener('click', async () => {
			const name = window.prompt('Floor name (leave blank when unavailable)', item.name || '');
			if (name === null) return;
			const floorNumber = window.prompt('Floor number', item.floor_number);
			if (floorNumber === null) return;
			try {
				await managementRequest(`/api/admin/floors/${item.id}`, {
					method: 'PUT',
					body: JSON.stringify({name, floor_number: floorNumber}),
				});
				await loadAdminManagement();
			} catch (error) {
				showManagementMessage(error.message, true);
			}
		});
		actions.append(edit);
		const remove = document.createElement('button');
		remove.type = 'button';
		remove.className = 'table-action danger-action';
		remove.textContent = 'Delete';
		remove.addEventListener('click', async () => {
			if (!window.confirm(`Delete ${item.name}? Floors with linked rooms or devices cannot be deleted.`)) return;
			try {
				await managementRequest(`/api/admin/floors/${item.id}`, {method: 'DELETE'});
				await loadAdminManagement();
			} catch (error) {
				showManagementMessage(error.message, true);
			}
		});
		actions.append(remove);
		row.append(actions);
		floorsBody.append(row);
	});
	if (!data.floors.length) floorsBody.append(managementEmptyRow(4, 'No registered floors for this campus.'));
}

function managementEmptyRow(columns, message) {
	const row = document.createElement('tr');
	const cell = document.createElement('td');
	cell.colSpan = columns;
	cell.className = 'empty-state';
	cell.textContent = message;
	row.append(cell);
	return row;
}

function renderRooms(data, maps) {
	const body = document.getElementById('management-rooms');
	if (!body) return;
	body.replaceChildren();
	data.rooms.forEach(item => {
		const row = document.createElement('tr');
		managementCell(row, item.name);
		managementCell(row, maps.buildingNames.get(item.building_id));
		managementCell(row, maps.floorNames.get(item.floor_id));
		managementCell(row, item.room_type);
		managementCell(row, item.capacity);
		const actions = document.createElement('td');
		actions.dataset.actionCell = 'true';
		const edit = document.createElement('button');
		edit.type = 'button';
		edit.className = 'table-action';
		edit.textContent = 'Edit';
		edit.addEventListener('click', async () => {
			const name = window.prompt('Room name', item.name);
			if (name === null) return;
			const type = window.prompt('Room type', item.room_type || '');
			if (type === null) return;
			const capacity = window.prompt('Capacity', item.capacity || '');
			if (capacity === null) return;
			try {
				await managementRequest(`/api/admin/rooms/${item.id}`, {
					method: 'PUT',
					body: JSON.stringify({name, room_type: type, capacity}),
				});
				await loadAdminManagement();
			} catch (error) {
				showManagementMessage(error.message, true);
			}
		});
		actions.append(edit);
		const remove = document.createElement('button');
		remove.type = 'button';
		remove.className = 'table-action danger-action';
		remove.textContent = 'Delete';
		remove.addEventListener('click', async () => {
			if (!window.confirm(`Delete ${item.name}? Rooms with linked devices cannot be deleted.`)) return;
			try {
				await managementRequest(`/api/admin/rooms/${item.id}`, {method: 'DELETE'});
				await loadAdminManagement();
			} catch (error) {
				showManagementMessage(error.message, true);
			}
		});
		actions.append(remove);
		row.append(actions);
		body.append(row);
	});
	if (!data.rooms.length) body.append(managementEmptyRow(6, 'No registered rooms for this campus.'));
}

function renderEquipment(data, maps) {
	const body = document.getElementById('management-equipment');
	if (!body) return;
	body.replaceChildren();
	data.equipment.forEach(item => {
		const row = document.createElement('tr');
		managementCell(row, item.name);
		managementCell(row, item.equipment_type);
		managementCell(row, maps.buildingNames.get(item.building_id));
		managementCell(row, maps.roomNames.get(item.room_id));
		managementCell(row, item.status || 'Status unavailable');
		const actions = document.createElement('td');
		actions.dataset.actionCell = 'true';
		const edit = document.createElement('button');
		edit.type = 'button';
		edit.className = 'table-action';
		edit.textContent = 'Edit';
		edit.addEventListener('click', async () => {
			const name = window.prompt('Device name', item.name);
			if (name === null) return;
			const type = window.prompt('Device category', item.equipment_type || '');
			if (type === null) return;
			try {
				await managementRequest(`/api/admin/equipment/${item.id}`, {
					method: 'PUT',
					body: JSON.stringify({name, equipment_type: type}),
				});
				await loadAdminManagement();
			} catch (error) {
				showManagementMessage(error.message, true);
			}
		});
		actions.append(edit);
		const remove = document.createElement('button');
		remove.type = 'button';
		remove.className = 'table-action danger-action';
		remove.textContent = 'Delete';
		remove.addEventListener('click', async () => {
			if (!window.confirm(`Delete ${item.name}? Devices with linked sensors cannot be deleted.`)) return;
			try {
				await managementRequest(`/api/admin/equipment/${item.id}`, {method: 'DELETE'});
				await loadAdminManagement();
			} catch (error) {
				showManagementMessage(error.message, true);
			}
		});
		actions.append(remove);
		row.append(actions);
		body.append(row);
	});
	if (!data.equipment.length) body.append(managementEmptyRow(6, 'No registered equipment for this campus.'));
}

function renderAlerts(data) {
	const body = document.getElementById('management-alerts');
	if (!body) return;
	body.replaceChildren();
	data.alerts.forEach(alert => {
		const row = document.createElement('tr');
		managementCell(row, alert.message || alert.problem_name || alert.alert_type);
		managementCell(row, alert.room_name || alert.building_name || 'Campus-wide');
		managementCell(row, alert.severity);
		managementCell(row, alert.data_source || 'Source not recorded');
		managementCell(row, alert.status);
		const actions = document.createElement('td');
		actions.dataset.actionCell = 'true';
		const action = alert.status === 'Resolved' ? 'reopen' : 'acknowledge';
		const button = document.createElement('button');
		button.type = 'button';
		button.className = 'table-action';
		button.textContent = alert.status === 'Resolved' ? 'Reopen' : 'Acknowledge';
		button.addEventListener('click', async () => {
			const payload = {action};
			if (action === 'reopen') payload.resolution_note = '';
			try {
				await managementRequest(`/api/alerts/${alert.id}/workflow`, {
					method: 'POST',
					body: JSON.stringify(payload),
				});
				await loadAdminManagement();
			} catch (error) {
				showManagementMessage(error.message, true);
			}
		});
		actions.append(button);
		row.append(actions);
		body.append(row);
	});
	if (!data.alerts.length) body.append(managementEmptyRow(6, 'No source-attributed alerts are available.'));
}

function renderSecurity(data) {
	const devices = document.getElementById('management-security-devices');
	const incidents = document.getElementById('management-security-incidents');
	const events = document.getElementById('management-security-events');
	if (devices) {
		devices.replaceChildren();
		data.devices.forEach(item => {
			const row = document.createElement('tr');
			managementCell(row, `${item.name} · ${item.device_id}`);
			managementCell(row, item.room_name || item.location || `Room ${item.room_id}`);
			managementCell(row, item.status);
			managementCell(row, item.last_communication_at);
			devices.append(row);
		});
		if (!data.devices.length) devices.append(managementEmptyRow(4, 'No cameras or access devices are registered.'));
	}
	if (incidents) {
		incidents.replaceChildren();
		data.incidents.forEach(item => {
			const row = document.createElement('tr');
			managementCell(row, `${item.title} · ${item.description}`);
			managementCell(row, item.severity);
			managementCell(row, item.status);
			const actions = document.createElement('td');
			actions.dataset.actionCell = 'true';
			const button = document.createElement('button');
			button.type = 'button';
			button.className = 'table-action';
			button.textContent = item.status === 'Resolved' ? 'Reopen' : 'Resolve';
			button.addEventListener('click', async () => {
				try {
					await managementRequest(`/api/admin/security/incidents/${item.id}`, {
						method: 'PATCH',
						body: JSON.stringify({status: item.status === 'Resolved' ? 'Open' : 'Resolved'}),
					});
					await loadAdminManagement();
				} catch (error) {
					showManagementMessage(error.message, true);
				}
			});
			actions.append(button);
			row.append(actions);
			incidents.append(row);
		});
		if (!data.incidents.length) incidents.append(managementEmptyRow(4, 'No security incidents are recorded.'));
	}
	if (events) {
		events.replaceChildren();
		data.events.forEach(item => {
			const row = document.createElement('tr');
			managementCell(row, item.occurred_at);
			managementCell(row, item.event_type);
			managementCell(row, item.location);
			managementCell(row, item.actor_label);
			managementCell(row, item.source);
			events.append(row);
		});
		if (!data.events.length) events.append(managementEmptyRow(5, 'No security events are recorded.'));
	}
}

function renderAcademicRecords(data, section) {
	const body = document.getElementById('management-academic-records');
	if (!body) return;
	body.replaceChildren();
	data.records.forEach(item => {
		const row = document.createElement('tr');
		managementCell(row, item.name);
		managementCell(row, item.department);
		managementCell(row, item.title);
		managementCell(row, item.username || 'Profile only');
		const actions = document.createElement('td');
		const edit = document.createElement('button');
		edit.type = 'button';
		edit.className = 'table-action';
		edit.textContent = 'Edit';
		edit.addEventListener('click', async () => {
			const name = window.prompt('Faculty name', item.name);
			if (name === null) return;
			const department = window.prompt('Department', item.department || '');
			if (department === null) return;
			const title = window.prompt('Title', item.title || 'Faculty');
			if (title === null) return;
			try {
				await managementRequest(`/api/admin/faculty/${item.id}`, {
					method: 'PUT',
					body: JSON.stringify({name, department, title}),
				});
				await loadAdminManagement();
			} catch (error) {
				showManagementMessage(error.message, true);
			}
		});
		actions.append(edit);
		row.append(actions);
		body.append(row);
	});
	const columns = 5;
	if (!data.records.length) body.append(managementEmptyRow(columns, 'No academic profiles are saved.'));

	const facultySelect = document.querySelector('[data-faculty-options]');
	if (facultySelect) {
		facultySelect.replaceChildren(new Option('Choose faculty', ''));
		data.records.forEach(item => facultySelect.add(new Option(item.name, item.username || '')));
	}
	const classSelects = document.querySelectorAll('[data-class-options]');
	classSelects.forEach(select => {
		select.replaceChildren(new Option('Choose a class', ''));
		data.classes.forEach(item => select.add(new Option(`${item.course_code} · ${item.name}`, item.id)));
	});
}

function renderUsers(data) {
	const body = document.getElementById('management-users');
	if (!body) return;
	body.replaceChildren();
	data.users.forEach(user => {
		const row = document.createElement('tr');
		managementCell(row, user.display_name);
		managementCell(row, user.username);
		managementCell(row, user.role);
		managementCell(row, user.status);
		const actions = document.createElement('td');
		actions.dataset.actionCell = 'true';
		const edit = document.createElement('button');
		edit.type = 'button';
		edit.className = 'table-action';
		edit.textContent = 'Change role';
		edit.disabled = user.username === window.CURRENT_USERNAME;
		edit.addEventListener('click', async () => {
			const role = window.prompt(
				'Enter a role: Administrator, Faculty, Maintenance Staff, Security Staff',
				user.role,
			);
			if (role === null || role === user.role) return;
			try {
				await managementRequest(`/api/admin/users/${encodeURIComponent(user.username)}`, {
					method: 'PATCH',
					body: JSON.stringify({role}),
				});
				await loadAdminManagement();
			} catch (error) {
				showManagementMessage(error.message, true);
			}
		});
		actions.append(edit);
		const button = document.createElement('button');
		button.type = 'button';
		button.className = 'table-action';
		button.textContent = user.status === 'Active' ? 'Deactivate' : 'Reactivate';
		button.disabled = user.username === window.CURRENT_USERNAME;
		button.addEventListener('click', async () => {
			try {
				await managementRequest(`/api/admin/users/${encodeURIComponent(user.username)}`, {
					method: 'PATCH',
					body: JSON.stringify({status: user.status === 'Active' ? 'Inactive' : 'Active'}),
				});
				await loadAdminManagement();
			} catch (error) {
				showManagementMessage(error.message, true);
			}
		});
		actions.append(button);
		row.append(actions);
		body.append(row);
	});
	if (!data.users.length) body.append(managementEmptyRow(5, 'No campus user accounts are available.'));
}

let managementLoadInProgress = false;

async function loadAdminManagement() {
	const root = document.querySelector('[data-admin-management-section]');
	if (!root || managementLoadInProgress) return;
	managementLoadInProgress = true;
	const section = root.dataset.adminManagementSection;
	try {
		let query = '';
		if (['buildings', 'rooms', 'equipment'].includes(section)) {
			const picker = document.getElementById('management-campus-picker');
			if (picker) root.dataset.managementCampusId = picker.value;
			query = `?campus_id=${encodeURIComponent(root.dataset.managementCampusId || '')}`;
		}
		const data = await managementRequest(`/api/admin/management/${encodeURIComponent(section)}${query}`);
		if (['buildings', 'rooms', 'equipment'].includes(section)) {
			const maps = renderInventoryOptions(data);
			renderBuildings(data, maps);
			renderRooms(data, maps);
			renderEquipment(data, maps);
		} else if (section === 'alerts') renderAlerts(data);
		else if (section === 'security') renderSecurity(data);
		else if (section === 'faculty') renderAcademicRecords(data, section);
		else if (section === 'users') renderUsers(data);
		showManagementMessage(`${section[0].toUpperCase()}${section.slice(1)} loaded from MongoDB.`);
	} catch (error) {
		showManagementMessage(`Unable to load records: ${error.message}`, true);
		console.error(error);
	} finally {
		managementLoadInProgress = false;
	}
}

function bindCreateForm(formId, buildRequest) {
	const form = document.getElementById(formId);
	if (!form) return;
	form.addEventListener('submit', async event => {
		event.preventDefault();
		try {
			const {url, payload} = buildRequest(new FormData(form));
			await managementRequest(url, {method: 'POST', body: JSON.stringify(payload)});
			showManagementMessage('Record saved to MongoDB.');
			form.reset();
			await loadAdminManagement();
		} catch (error) {
			showManagementMessage(error.message, true);
		}
	});
}

document.addEventListener('DOMContentLoaded', () => {
	const root = document.querySelector('[data-admin-management-section]');
	if (!root) return;
	const section = root.dataset.adminManagementSection;
	const campusId = () => root.dataset.managementCampusId;
	const picker = document.getElementById('management-campus-picker');
	if (picker) picker.addEventListener('change', () => {
		root.dataset.managementCampusId = picker.value;
		loadAdminManagement();
		if (['buildings', 'rooms', 'equipment', 'alerts', 'security'].includes(section)) {
			window.setInterval(loadAdminManagement, 15000);
		}
	});

	bindCreateForm('building-create-form', form => ({
		url: `/api/admin/campuses/${encodeURIComponent(campusId())}/buildings`,
		payload: {name: form.get('name'), category: form.get('category')},
	}));
	bindCreateForm('floor-create-form', form => ({
		url: `/api/admin/buildings/${encodeURIComponent(form.get('building_id'))}/floors`,
		payload: {floor_number: form.get('floor_number'), name: form.get('name')},
	}));
	bindCreateForm('room-create-form', form => ({
		url: `/api/admin/buildings/${encodeURIComponent(form.get('building_id'))}/rooms`,
		payload: {
			floor_id: form.get('floor_id') || null,
			name: form.get('name'),
			room_type: form.get('room_type'),
			type: form.get('type') || null,
			capacity: form.get('capacity') || null,
			confidence: form.get('confidence') ? Number(form.get('confidence')) : null,
		},
	}));
	bindCreateForm('equipment-create-form', form => ({
		url: `/api/admin/buildings/${encodeURIComponent(form.get('building_id'))}/equipment`,
		payload: {
			room_id: form.get('room_id') || null,
			name: form.get('name'),
			equipment_type: form.get('equipment_type'),
			quantity: form.get('quantity') ? Number(form.get('quantity')) : null,
			confidence: form.get('confidence') ? Number(form.get('confidence')) : null,
		},
	}));
	bindCreateForm('user-create-form', form => {
		const payload = Object.fromEntries(form.entries());
		if (payload.semester) payload.semester = Number(payload.semester);
		return {url: '/api/admin/users', payload};
	});
	bindCreateForm('security-incident-form', form => ({
		url: '/api/admin/security/incidents',
		payload: Object.fromEntries(form.entries()),
	}));
	bindCreateForm('faculty-class-assignment-form', form => ({
		url: `/api/admin/classes/${encodeURIComponent(form.get('class_id'))}/faculty`,
		payload: {username: form.get('username')},
	}));

	loadAdminManagement();
});
