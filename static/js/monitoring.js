function monitoringDateInput(date) {
	return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
}

async function loadMonitoringReadings() {
	const button = document.getElementById('monitor-apply');
	const params = new URLSearchParams();
	const buildingId = document.getElementById('monitor-building').value;
	const sensorType = document.getElementById('monitor-type').value;
	const dataSource = document.getElementById('monitor-source').value;
	const start = document.getElementById('monitor-start').value;
	const end = document.getElementById('monitor-end').value;
	if (buildingId) params.set('building_id', buildingId);
	if (sensorType) params.set('sensor_type', sensorType);
	if (dataSource) params.set('source', dataSource);
	if (start) params.set('start', start);
	if (end) params.set('end', end);
	const statusBadge = document.getElementById('monitoring-updated');
	if (statusBadge) {
		statusBadge.textContent = '● Updating…';
		statusBadge.className = 'status-tag warning';
	}
	try {
		const response = await fetch(`/api/monitoring/readings?${params}`);
		const result = await response.json();
		if (!response.ok) throw new Error(result.error || 'Unable to load sensor readings.');
		const readings = result.readings.slice().reverse();
		const buildingNames = new Map((window.MONITORING_BUILDINGS || []).map(item => [item.id, item.name]));
		const grouped = new Map();
		readings.forEach(item => {
			const key = `${item.source || 'Unknown'} · ${item.sensor_type || 'Sensor'} (${item.unit || ''})`;
			if (!grouped.has(key)) grouped.set(key, []);
			grouped.get(key).push(item);
		});
		const traces = [...grouped.entries()].map(([name, points]) => ({
			x: points.map(item => item.recorded_at),
			y: points.map(item => item.value),
			name,
			type: 'scatter',
			mode: 'lines',
		}));
		if (typeof Plotly !== 'undefined') {
			Plotly.newPlot('monitoring-chart', traces, {
				margin: {t: 10, r: 12, b: 45, l: 48},
				paper_bgcolor: 'transparent',
				plot_bgcolor: 'transparent',
				font: {family: 'DM Sans', color: '#6c737f'},
				xaxis: {gridcolor: '#edf0ed', title: 'Recorded at'},
				yaxis: {gridcolor: '#edf0ed', title: 'Sensor value'},
				legend: {orientation: 'h', y: -0.25},
			}, {displayModeBar: false, responsive: true});
		}
		const rows = document.getElementById('monitoring-rows');
		rows.replaceChildren();
		if (!readings.length) {
			rows.innerHTML = '<tr><td colspan="6" class="empty-state">No readings match these filters.</td></tr>';
		} else {
			readings.slice().reverse().slice(-100).reverse().forEach(item => {
				const row = document.createElement('tr');
				const cells = [
					new Date(item.recorded_at).toLocaleString(),
					buildingNames.get(item.building_id) || `Building ${item.building_id}`,
					item.sensor_type || 'Unknown sensor',
					`${item.value} ${item.unit || ''}`,
					item.source || 'Unknown source',
					item.sensor_status || 'Unknown',
				];
				cells.forEach(value => {
					const cell = document.createElement('td');
					cell.textContent = value;
					row.append(cell);
				});
				rows.append(row);
			});
		}
		document.getElementById('monitoring-source').textContent = `${result.source} · ${readings.length} samples`;
		document.getElementById('monitoring-updated').textContent = `● Updated ${new Date().toLocaleTimeString()}`;
		document.getElementById('monitoring-updated').className = 'status-tag good';
	} catch (error) {
		document.getElementById('monitoring-updated').textContent = '● Update failed';
		document.getElementById('monitoring-updated').className = 'status-tag critical';
		document.getElementById('monitoring-rows').innerHTML = `<tr><td colspan="6" class="empty-state">${error.message}</td></tr>`;
	} finally {
		button.disabled = false;
	}
}

document.addEventListener('DOMContentLoaded', () => {
	const now = new Date();
	const yesterday = new Date(now.getTime() - 24 * 60 * 60 * 1000);
	document.getElementById('monitor-start').value = monitoringDateInput(yesterday);
	document.getElementById('monitor-end').value = monitoringDateInput(now);
	document.getElementById('monitor-apply').addEventListener('click', loadMonitoringReadings);
	document.getElementById('monitor-building').addEventListener('change', loadMonitoringReadings);
	document.getElementById('monitor-type').addEventListener('change', loadMonitoringReadings);
	document.getElementById('monitor-source').addEventListener('change', loadMonitoringReadings);
	loadMonitoringReadings();
	window.setInterval(loadMonitoringReadings, 15000);
});
