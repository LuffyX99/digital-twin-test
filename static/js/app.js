function renderEnergyChart(points) {
	const el = document.getElementById('energy-chart');
	if (!el) return;
	window.whenPlotlyReady(Plotly => {
		if (!Plotly) {
			el.textContent = 'Chart unavailable — the chart library could not be loaded.';
			return;
		}
		const x = points.map(point => point.hour);
		const y = points.map(point => point.value);
		Plotly.newPlot(el, [{x, y, type:'scatter', mode:'lines', line:{color:'#ee6c4d', width:3, shape:'spline'}, fill:'tozeroy', fillcolor:'rgba(238,108,77,.10)', hovertemplate:'%{y} kWh<extra></extra>'}], {margin:{t:8,r:12,b:28,l:38}, paper_bgcolor:'transparent', plot_bgcolor:'transparent', font:{family:'DM Sans', color:'#6c737f'}, xaxis:{gridcolor:'#edf0ed', zeroline:false}, yaxis:{gridcolor:'#edf0ed', zeroline:false}, hovermode:'x unified'}, {displayModeBar:false, responsive:true});
	});
}

async function refreshDashboardMetrics() {
	const stats = document.querySelectorAll('[data-dashboard-stat]');
	if (!stats.length) return;
	const errorNotice = document.getElementById('dashboard-metrics-error');
	const dataNotice = document.getElementById('dashboard-data-message');
	const connectionStatus = document.getElementById('server-connection-status');
	try {
		const response = await fetch('/api/dashboard/metrics');
		const data = await response.json().catch(() => ({}));
		if (!response.ok) throw new Error(data.error || `Dashboard metrics request failed (${response.status}).`);
		if (!data.metrics || typeof data.calculated_at !== 'string') throw new Error('The dashboard metrics response is incomplete.');
		const metricNames = {
			buildings: 'buildings',
			floors: 'floors',
			rooms: 'rooms',
			equipment: 'equipment',
			connected_devices: 'connected_devices',
			active_alerts: 'active_alerts',
			pending_maintenance: 'pending_maintenance',
			completed_maintenance: 'completed_maintenance',
		};
		const values = Array.from(stats, element => {
			const key = metricNames[element.dataset.dashboardStat];
			const value = data.metrics[key];
			if (!key || !Number.isInteger(value) || value < 0) {
				throw new Error(`The database returned an invalid ${element.dataset.dashboardStat} count.`);
			}
			return { element, value };
		});
		for (const { element, value } of values) {
			element.textContent = String(value);
			element.dataset.loaded = 'true';
		}
		if (dataNotice) dataNotice.textContent = data.data_quality_message || '';
		const dataSource = document.getElementById('dashboard-data-source-status');
		if (dataSource) dataSource.textContent = data.metrics.data_source_status || 'No authorized live device data';
		const lastUpdated = document.getElementById('dashboard-last-updated');
		if (lastUpdated) lastUpdated.textContent = `${data.calculated_at.replace('T', ' ').replace(/\+00:00$/, ' UTC')}`;
		if (connectionStatus) {
			connectionStatus.textContent = 'Database connected';
			connectionStatus.className = 'live-status-pill connected';
		}
		if (errorNotice) {
			errorNotice.textContent = '';
			errorNotice.hidden = true;
		}
		const connected = data.metrics.connected_devices;
		const known = data.metrics.known_devices ?? connected;
		const ratio = known > 0 ? Math.min(100, Math.round(connected * 100 / known)) : 0;
		const donut = document.querySelector('.device-donut');
		if (donut) {
			donut.style.setProperty('--connected', `${ratio}%`);
			const value = donut.querySelector('strong');
			if (value) value.textContent = String(connected);
		}
		const legend = document.querySelectorAll('.device-legend b');
		if (legend[0]) legend[0].textContent = String(connected);
		if (legend[1]) legend[1].textContent = String(Math.max(0, known - connected));
	} catch (error) {
		const message = `Unable to load dashboard statistics: ${error.message}`;
		if (errorNotice) {
			errorNotice.textContent = message;
			errorNotice.hidden = false;
		}
		if (connectionStatus) {
			connectionStatus.textContent = 'Database unavailable';
			connectionStatus.className = 'live-status-pill disconnected';
		}
		for (const element of stats) {
			if (element.dataset.loaded !== 'true') element.textContent = 'Unavailable';
		}
		console.error(message, error);
	}
}

function appendDashboardNotification(item) {
	const list = document.getElementById('notification-list');
	if (!list) return;
	if (item.id && list.querySelector(`[data-alert-id="${item.id}"]`)) return;
	const empty = list.querySelector('.empty-state');
	if (empty) empty.remove();
	const row = document.createElement('div');
	row.className = 'alert-row';
	if (item.id) row.dataset.alertId = item.id;
	const icon = document.createElement('span');
	icon.className = `alert-severity ${(item.severity || 'Info').toLowerCase()}`;
	icon.textContent = item.severity === 'Info' ? 'i' : '!';
	const detail = document.createElement('div');
	const message = document.createElement('strong');
	message.textContent = item.message || 'Campus notification';
	const timestamp = document.createElement('small');
	timestamp.textContent = `${item.room_name || item.building_name || 'Campus-wide'} · ${item.created_at || 'Just now'} · ${item.data_source || 'Campus event'}`;
	detail.append(message, timestamp);
	const severity = document.createElement('span');
	severity.className = `status-tag ${item.severity === 'Critical' ? 'critical' : item.severity === 'Warning' ? 'warning' : 'good'}`;
	severity.textContent = item.severity || 'Info';
	row.append(icon, detail, severity);
	list.prepend(row);
	while (list.children.length > 8) list.lastElementChild.remove();
}

async function refreshDashboardNotifications() {
	const list = document.getElementById('notification-list');
	const hasStatus = document.getElementById('dashboard-data-source-status');
	if (!list && !hasStatus) return;
	try {
		const response = await fetch('/api/notifications');
		if (!response.ok) throw new Error('Unable to refresh campus notifications.');
		const data = await response.json();
		if (window.CURRENT_ROLE === 'Faculty') {
			const pending = document.getElementById('pending-maintenance-count');
			if (pending && Number.isInteger(data.metrics.pending_maintenance)) {
				pending.textContent = String(data.metrics.pending_maintenance);
			}
		}
		if (!list) return;
		list.replaceChildren();
		if (!data.notifications.length) {
			const empty = document.createElement('div');
			empty.className = 'empty-state';
			empty.textContent = 'No notifications for your role. New events will appear here live.';
			list.append(empty);
		} else data.notifications.slice(0, 8).forEach(appendDashboardNotification);
	} catch (error) {
		const list = document.getElementById('notification-list');
		if (list) {
			list.replaceChildren();
			const message = document.createElement('div');
			message.className = 'empty-state';
			message.textContent = `Unable to load notifications: ${error.message}`;
			list.append(message);
		}
		console.error(error);
	}
}

function startDashboardLive() {
	if (!document.getElementById('notification-list') && !document.getElementById('dashboard-data-source-status')) return;
	const campusPicker = document.getElementById('dashboard-campus-picker');
	if (campusPicker) {
		campusPicker.addEventListener('change', () => {
			window.location.assign(`/dashboard?campus_id=${encodeURIComponent(campusPicker.value)}`);
		});
	}
	if (typeof window.io === 'function') {
		const socket = window.io({transports: ['websocket', 'polling']});
		socket.on('connect', () => {
			const connectionStatus = document.getElementById('server-connection-status');
			if (connectionStatus) {
				connectionStatus.textContent = 'Live events connected';
				connectionStatus.className = 'live-status-pill connected';
			}
			if (window.DASHBOARD_CAMPUS_ID) socket.emit('subscribe_campus', {campus_id: window.DASHBOARD_CAMPUS_ID});
		});
		socket.on('disconnect', () => {
			const connectionStatus = document.getElementById('server-connection-status');
			if (connectionStatus) {
				connectionStatus.textContent = 'Live events disconnected';
				connectionStatus.className = 'live-status-pill disconnected';
			}
		});
		socket.on('maintenance_update', () => {
			refreshDashboardMetrics();
			refreshDashboardNotifications();
		});
		socket.on('campus_stats_updated', event => {
			if (!event?.campus_id || event.campus_id === window.DASHBOARD_CAMPUS_ID) refreshDashboardMetrics();
		});
		socket.on('campus_notification', appendDashboardNotification);
		socket.on('campus_twin_snapshot', snapshot => {
			const metrics = snapshot.metrics || {};
			const values = document.querySelectorAll('.condition-list strong');
			if (values[0]) values[0].textContent = Number.isFinite(metrics.temperature) ? `${metrics.temperature}°C` : 'Data Not Available';
			if (values[1]) values[1].textContent = Number.isFinite(metrics.water) ? `${metrics.water} L` : 'Data Not Available';
			if (values[2]) values[2].textContent = Number.isFinite(metrics.occupancy) ? `${metrics.occupancy}%` : 'Data Not Available';
		});
	}
	refreshDashboardMetrics();
	refreshDashboardNotifications();
	window.setInterval(refreshDashboardMetrics, 15000);
	window.setInterval(refreshDashboardNotifications, 15000);
}

async function publishCampusAnnouncement() {
	const message = window.prompt('Enter the campus announcement:');
	if (!message || !message.trim()) return;
	try {
		const response = await fetch('/api/announcements', {
			method: 'POST',
			headers: {'Content-Type': 'application/json'},
			body: JSON.stringify({message: message.trim(), audience_roles: ['Faculty']}),
		});
		const result = await response.json();
		if (!response.ok) throw new Error(result.error || 'Unable to publish announcement.');
	} catch (error) {
		window.alert(error.message);
	}
}

function addWorkspaceTools() {
	const topActions = document.querySelector('.top-actions');
	if (!topActions || document.querySelector('.workspace-search')) return;
	const style = document.createElement('style'); style.textContent = `.workspace-search{display:flex;align-items:center;gap:7px;background:#f5f7f5;border:1px solid #e8ebe7;border-radius:5px;padding:7px 9px;color:#9ba39f}.workspace-search input{width:138px;border:0;outline:0;background:transparent;color:#20252b;font:11px 'DM Sans'}.workspace-search kbd{font:10px 'DM Sans';border:1px solid #dce2dc;border-radius:3px;padding:1px 4px}.profile-wrap{position:relative}.profile-button{border:0;background:none;color:#69716e;font:600 11px 'DM Sans';cursor:pointer}.profile-button span{color:#ee6c4d;margin-left:3px}.profile-menu{position:absolute;display:none;z-index:10;right:0;top:35px;width:190px;padding:14px;background:#fff;border:1px solid #e8ebe7;border-radius:7px;box-shadow:0 14px 32px rgba(34,44,38,.12)}.profile-menu.open{display:block}.profile-menu strong,.profile-menu small,.profile-menu a{display:block}.profile-menu strong{font:600 12px 'Space Grotesk'}.profile-menu small{color:#7c838b;font-size:10px;margin:3px 0 12px}.profile-menu a{padding:8px 0;border-top:1px solid #eef1ed;font-size:11px}.profile-menu .logout-link{color:#c54d43}.campus-modal-backdrop{position:fixed;inset:0;z-index:20;display:grid;place-items:center;background:rgba(25,37,31,.42);backdrop-filter:blur(4px);padding:20px}.campus-modal{position:relative;width:min(470px,100%);background:#fff;border-radius:10px;padding:28px;box-shadow:0 24px 80px rgba(20,30,25,.22)}.campus-modal h2{font-size:24px;margin:5px 0 12px}.modal-close{position:absolute;right:17px;top:14px;border:0;background:none;color:#7c838b;font-size:25px;cursor:pointer}.modal-stats{display:grid;grid-template-columns:repeat(3,1fr);gap:1px;background:#e8ebe7;margin:22px 0;border:1px solid #e8ebe7;border-radius:6px;overflow:hidden}.modal-stats div{background:#f8faf8;padding:13px}.modal-stats small,.modal-stats strong{display:block}.modal-stats small{font-size:10px;color:#7c838b}.modal-stats strong{font:600 15px 'Space Grotesk';margin-top:5px}.good-text{color:#21845d}.search-match{outline:2px solid rgba(238,108,77,.22);outline-offset:2px}`; document.head.appendChild(style);
	const searchLabel = document.createElement('label');
	searchLabel.className = 'workspace-search';
	searchLabel.innerHTML = '<span>⌕</span><input placeholder="Search campus..." aria-label="Search campus"><kbd>/</kbd>';
	const profileWrap = document.createElement('div');
	profileWrap.className = 'profile-wrap';
	const profileButton = document.createElement('button');
	profileButton.className = 'profile-button';
	profileButton.setAttribute('aria-label', 'Open profile menu');
	profileButton.textContent = `${String(window.CURRENT_USER || 'User').slice(0, 2).toUpperCase()} `;
	const profileArrow = document.createElement('span');
	profileArrow.textContent = '⌄';
	profileButton.append(profileArrow);
	const profileMenu = document.createElement('div');
	profileMenu.className = 'profile-menu';
	const profileName = document.createElement('strong');
	profileName.textContent = window.CURRENT_USER || 'User';
	const profileRole = document.createElement('small');
	profileRole.textContent = window.CURRENT_ROLE || 'Campus user';
	const logoutLink = document.createElement('a');
	logoutLink.href = '/logout';
	logoutLink.className = 'logout-link';
	logoutLink.textContent = 'Sign out';
	profileMenu.append(profileName, profileRole, logoutLink);
	profileWrap.append(profileButton, profileMenu);
	topActions.prepend(profileWrap, searchLabel);
	const search = document.querySelector('.workspace-search input');
	search.addEventListener('input', event => { const term = event.target.value.toLowerCase(); document.querySelectorAll('a, .panel, .metric-card, .sensor-item, tr').forEach(item => { if (item.closest('.sidebar') || item.closest('.topbar')) return; item.classList.toggle('search-match', !term || item.textContent.toLowerCase().includes(term)); }); });
	document.addEventListener('keydown', event => { if (event.key === '/' && document.activeElement !== search) { event.preventDefault(); search.focus(); } });
	profileButton.addEventListener('click', () => profileMenu.classList.toggle('open'));
	logoutLink.addEventListener('click', event => { if (!window.confirm('Are you sure you want to logout?')) event.preventDefault(); });
}

function startLiveClock() {
	const date = document.querySelector('.date');
	const dashboardDate = window.location.pathname === '/dashboard'
		? document.querySelector('.page-head .eyebrow')
		: null;
	if (!date && !dashboardDate) return;
	const update = () => {
		const now = new Date();
		if (date) {
			date.textContent = new Intl.DateTimeFormat('en', {
				weekday: 'short',
				month: 'short',
				day: 'numeric',
				hour: '2-digit',
				minute: '2-digit',
			}).format(now);
		}
		if (dashboardDate) {
			const currentDate = new Intl.DateTimeFormat('en-GB', {
				weekday: 'long',
				day: 'numeric',
				month: 'long',
				year: 'numeric',
			}).format(now);
			const currentTime = new Intl.DateTimeFormat('en-US', {
				hour: '2-digit',
				minute: '2-digit',
				second: '2-digit',
				hour12: true,
			}).format(now);
			dashboardDate.textContent = `${currentDate} · ${currentTime}`;
		}
	};
	update();
	setInterval(update, 1000);
}
document.addEventListener('DOMContentLoaded', () => { addWorkspaceTools(); startLiveClock(); startDashboardLive(); });

let campusMapInstance;
let campusMarkers = [];
let activeCampus;
let campusBuildings = [];

function campusLabel(campus) {
	const location = [campus.city, campus.state, campus.country]
		.filter(value => value && value !== 'Not applicable' && value !== 'Development environment');
	return location.join(', ') || 'Location unavailable';
}

function hasCampusCoordinates(campus) {
	return campus.latitude !== null && campus.latitude !== undefined && campus.longitude !== null
		&& campus.longitude !== undefined && Number.isFinite(Number(campus.latitude))
		&& Number.isFinite(Number(campus.longitude));
}

function campusMapInit() {
	if (!document.getElementById('leaflet-map') || typeof L === 'undefined') return;
	activeCampus = window.SELECTED_CAMPUS;
	campusMapInstance = L.map('leaflet-map', { zoomControl: true });
	const campuses = (window.CAMPUS_DATA || []).filter(hasCampusCoordinates);
	if (campuses.length) {
		const bounds = L.latLngBounds(campuses.map(campus => [campus.latitude, campus.longitude]));
		if (bounds.isValid()) {
			campusMapInstance.fitBounds(bounds.pad(0.35));
		} else {
			campusMapInstance.setView([14.5, 75.5], 7);
		}
	} else {
		campusMapInstance.setView([14.5, 75.5], 7);
	}
	L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19, attribution: '&copy; OpenStreetMap contributors' }).addTo(campusMapInstance);
	renderCampusMarkers();
	document.querySelectorAll('[data-filter]').forEach(input => input.addEventListener('change', applyMapFilters));
	document.querySelectorAll('.twin-building').forEach(button => button.addEventListener('click', () => showBuildingDrawer(Number(button.dataset.buildingId))));
	document.getElementById('campus-search').addEventListener('keydown', event => { if (event.key === 'Enter') searchCampuses(); });
}

function renderCampusMarkers(campuses = []) {
	if (!campusMapInstance) return;
	campusMarkers.forEach(marker => marker.remove());
	campusMarkers = [];
	const visibleCampuses = (campuses.length ? campuses : []).filter(hasCampusCoordinates);
	if (!visibleCampuses.length) return;
	visibleCampuses.forEach(campus => {
		const marker = L.marker([campus.latitude, campus.longitude]).addTo(campusMapInstance);
		marker.bindPopup(`<strong>${campus.name}</strong><br>${campusLabel(campus)}`);
		marker.on('click', () => selectCampus(campus.id));
		campusMarkers.push(marker);
	});
	const bounds = L.latLngBounds(visibleCampuses.map(campus => [campus.latitude, campus.longitude]));
	if (bounds.isValid()) {
		campusMapInstance.fitBounds(bounds.pad(0.35));
	}
}

async function searchCampuses() {
	const query = document.getElementById('campus-search').value.trim().toLowerCase();
	const results = (window.CAMPUS_DATA || []).filter(campus => !query || [campus.name, campus.university, campus.city, campus.state, campus.country].join(' ').toLowerCase().includes(query));
	if (!query) {
		renderCampusMarkers([]);
		document.getElementById('campus-results').innerHTML = '<div class="campus-result empty-result">Type a college, university or city to search.</div>';
		return;
	}
	try {
		const response = await fetch(`/api/campuses/search?q=${encodeURIComponent(query)}`);
		const matches = response.ok ? await response.json() : [];
		const sourceResults = matches.length ? matches : results;
		if (sourceResults.length) {
			renderCampusMarkers(sourceResults);
			document.getElementById('campus-results').innerHTML = sourceResults.map(campus => `<div class="campus-result"><div><strong>${campus.name}</strong><small>${campusLabel(campus)}</small></div><button onclick="selectCampus(${campus.id})">Select campus</button></div>`).join('');
			return;
		}
		renderCampusMarkers([]);
		document.getElementById('campus-results').innerHTML = '<div class="campus-result empty-result">No matching college or place found. Try a city, university or state such as Karnataka.</div>';
	} catch (error) {
		renderCampusMarkers([]);
		document.getElementById('campus-results').innerHTML = '<div class="campus-result empty-result">Map search is temporarily unavailable. Use one of the saved campuses.</div>';
	}
}

async function selectExternalCampus(name, latitude, longitude, display) {
	const parts = decodeURIComponent(display).split(',').map(item => item.trim());
	const payload = {name: decodeURIComponent(name), university: '', address: decodeURIComponent(display), city: parts[parts.length - 3] || parts[0], state: parts[parts.length - 2] || '', country: parts[parts.length - 1] || 'India', latitude: Number(latitude), longitude: Number(longitude)};
	const response = await fetch('/api/campuses', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)});
	if (!response.ok) return;
	const campus = await response.json();
	window.CAMPUS_DATA.push(campus);
	renderCampusMarkers();
	await selectCampus(campus.id);
}

async function selectCampus(campusId) {
	const response = await fetch(`/api/campuses/${campusId}/select`, {method:'POST'});
	if (!response.ok) return;
	activeCampus = await response.json();
	window.SELECTED_CAMPUS = activeCampus;
	const campus = activeCampus.campus;
	if (hasCampusCoordinates(campus)) {
		campusMapInstance.setView([campus.latitude, campus.longitude], 15, {animate:true});
	}
	updateCampusPanel();
	renderTwinBuildings();
	window.dispatchEvent(new CustomEvent('campus:selected', {detail:activeCampus}));
	document.getElementById('campus-results').innerHTML = '';
}

function updateCampusPanel() {
	const campus = activeCampus.campus;
	const metrics = activeCampus.metrics;
	const available = (value, suffix = '') =>
		value === null || value === undefined ? 'Information Not Available' : `${value}${suffix}`;
	document.getElementById('current-campus-name').textContent = campus.name;
	document.getElementById('current-campus-place').textContent = campusLabel(campus);
	document.getElementById('selected-name').textContent = campus.name;
	document.getElementById('selected-location').textContent = campusLabel(campus);
	const verifiedBuildings = metrics.buildings > 0 ? metrics.buildings : 'Information Not Available';
	const liveSensors = metrics.sensors > 0 ? metrics.sensors : 'Data Not Available';
	const liveAlerts = metrics.data_source_status === 'Connected' ? metrics.alerts : 'Data Not Available';
	[['stat-buildings', verifiedBuildings], ['stat-sensors', liveSensors], ['stat-alerts', liveAlerts], ['stat-occupancy', available(metrics.occupancy, '%')], ['stat-energy', available(metrics.energy, ' kWh')], ['stat-water', available(metrics.water, ' L')]].forEach(([id, value]) => { document.getElementById(id).textContent = value; });
	document.getElementById('twin-title').textContent = `${campus.name} · illustrative 3D demo model`;
}

function renderTwinBuildings() {
	campusBuildings = activeCampus.buildings || [];
	const container = document.getElementById('twin-buildings');
	container.innerHTML = campusBuildings.map(building => `<button class="twin-building status-${building.status.toLowerCase()}" data-building-id="${building.id}" data-status="${building.status}"><span>${building.name.slice(0, 2)}</span><strong>${building.name}</strong><small>Illustrative geometry · ${building.data_source || 'Unavailable Data'}</small></button>`).join('');
	container.querySelectorAll('.twin-building').forEach(button => button.addEventListener('click', () => showBuildingDrawer(Number(button.dataset.buildingId))));
}

function applyMapFilters() {
	const enabled = new Set([...document.querySelectorAll('[data-filter]:checked')].map(input => input.dataset.filter));
	document.querySelectorAll('.twin-building').forEach(building => { building.hidden = !enabled.has(building.dataset.status); });
}

function clearMapFilters() { document.querySelectorAll('[data-filter]').forEach(input => { input.checked = true; }); applyMapFilters(); }

async function showBuildingDrawer(buildingId) {
	const building = campusBuildings.find(item => item.id === buildingId);
	if (!building) return;
	const sensorsResponse = await fetch(`/api/campuses/${activeCampus.campus.id}/sensors`);
	const sensors = sensorsResponse.ok ? (await sensorsResponse.json()).filter(sensor => sensor.building_id === buildingId) : [];
	const sensorFor = type => {
		const matching = sensors.filter(sensor => sensor.sensor_type === type);
		return matching.find(sensor => sensor.source === 'Real') || null;
	};
	const value = (type, unit, decimals = 0) => {
		const sensor = sensorFor(type);
		return sensor && Number.isFinite(Number(sensor.last_value))
			? `${Number(sensor.last_value).toFixed(decimals)}${unit}`
			: 'Data Not Available';
	};
	document.getElementById('drawer-name').textContent = building.name;
	document.getElementById('drawer-status').textContent = `● ${building.status}`;
	document.getElementById('drawer-status').className = `status-tag ${building.status === 'Normal' ? 'good' : ['Critical', 'Warning'].includes(building.status) ? building.status.toLowerCase() : 'warning'}`;
	document.getElementById('drawer-source').textContent = `Data source: ${sensors.length ? 'Authorized IoT Sensor Data' : 'Unavailable Data'} · illustrative layout`;
	document.getElementById('drawer-temp').textContent = value('Temperature', '°C', 1);
	document.getElementById('drawer-humidity').textContent = value('Humidity', '%');
	document.getElementById('drawer-co2').textContent = value('CO2', ' ppm');
	document.getElementById('drawer-occupancy').textContent = value('Occupancy', ' people');
	document.getElementById('drawer-energy').textContent = value('Electricity', ' kWh', 1);
	document.getElementById('drawer-water').textContent = value('Water', ' L');
	document.getElementById('drawer-link').href = `/building/${buildingId}`;
	document.getElementById('building-drawer').setAttribute('aria-hidden', 'false');
}

function closeBuildingDrawer() { document.getElementById('building-drawer').setAttribute('aria-hidden', 'true'); }
function openDigitalTwin() { document.getElementById('twin-buildings').scrollIntoView({behavior:'smooth', block:'start'}); }
function openCampusForm() { document.getElementById('campus-form-modal').setAttribute('aria-hidden', 'false'); }
function closeCampusForm() { document.getElementById('campus-form-modal').setAttribute('aria-hidden', 'true'); }
async function addCampus(event) {
	event.preventDefault();
	const payload = Object.fromEntries(new FormData(event.target).entries());
	const response = await fetch('/api/campuses', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)});
	if (!response.ok) return;
	const campus = await response.json();
	window.CAMPUS_DATA.push(campus);
	closeCampusForm();
	renderCampusMarkers();
	await selectCampus(campus.id);
}

document.addEventListener('DOMContentLoaded', () => {
	campusMapInit();
	const searchInput = document.getElementById('campus-search');
	if (searchInput) {
		searchInput.addEventListener('input', () => {
			const query = searchInput.value.trim();
			if (!query) {
				renderCampusMarkers([]);
				document.getElementById('campus-results').innerHTML = '';
				return;
			}
			searchCampuses();
		});
	}
});
