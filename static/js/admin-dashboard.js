function setAdminMetric(selector, key, metrics, suffix = '') {
	const element = document.querySelector(`[${selector}="${key}"]`);
	if (!element) return;
	const value = metrics[key];
	element.textContent = Number.isFinite(value) ? `${value}${suffix}` : 'Data unavailable';
}

async function refreshAdminOverview() {
	const campusId = window.ADMIN_DASHBOARD_CAMPUS_ID;
	const query = campusId ? `?campus_id=${encodeURIComponent(campusId)}` : '';
	const response = await fetch(`/api/admin/overview${query}`);
	const data = await response.json().catch(() => ({}));
	if (!response.ok) throw new Error(data.error || `Admin overview failed (${response.status}).`);
	if (!data.demo_campus || !data.demo_campus.metrics) {
		throw new Error('The admin overview response is incomplete.');
	}

	const demo = data.demo_campus.metrics;
	setAdminMetric('data-admin-stat', 'faculty', demo);
	setAdminMetric('data-admin-stat', 'occupancy', demo, '%');
	setAdminMetric('data-demo-stat', 'buildings', demo);
	setAdminMetric('data-demo-stat', 'floors', demo);
	setAdminMetric('data-demo-stat', 'rooms', demo);
	setAdminMetric('data-demo-stat', 'connected_devices', demo);
	setAdminMetric('data-demo-stat', 'active_alerts', demo);
	setAdminMetric('data-demo-stat', 'pending_maintenance', demo);
	setAdminMetric('data-demo-stat', 'completed_maintenance', demo);

	const updated = document.getElementById('demo-simulator-updated');
	if (updated) {
		updated.textContent = `DEMO / SIMULATED · ${data.calculated_at.replace('T', ' ').replace(/\+00:00$/, ' UTC')}`;
	}
}

async function advanceDemoTelemetry() {
	const status = document.getElementById('demo-simulator-updated');
	try {
		const response = await fetch('/api/simulation/tick', {method: 'POST'});
		const data = await response.json().catch(() => ({}));
		if (!response.ok) throw new Error(data.error || `Demo simulator failed (${response.status}).`);
		if (status) {
			status.textContent = `DEMO / SIMULATED · readings stored at ${data.generated_at.replace('T', ' ').replace(/\+00:00$/, ' UTC')}`;
		}
		await refreshAdminOverview();
	} catch (error) {
		if (status) status.textContent = `Demo telemetry unavailable: ${error.message}`;
		console.error(error);
	}
}

document.addEventListener('DOMContentLoaded', () => {
	document.querySelectorAll('.panel-more[data-href]').forEach((button) => {
		button.style.cursor = 'pointer';
		button.addEventListener('click', () => {
			window.location.href = button.dataset.href;
		});
	});
	if (!document.querySelector('[data-admin-stat]')) return;
	advanceDemoTelemetry();
	window.setInterval(advanceDemoTelemetry, 30000);
});
