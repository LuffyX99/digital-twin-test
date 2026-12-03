async function loadPredictionResults() {
	const status = document.getElementById('prediction-status');
	const params = new URLSearchParams();
	const buildingId = document.getElementById('prediction-building').value;
	if (buildingId) params.set('building_id', buildingId);
	status.textContent = 'Loading historical observations…';
	try {
		const response = await fetch(`/api/analytics/predictions?${params}`);
		const result = await response.json();
		if (!response.ok) throw new Error(result.error || 'Unable to load forecasts.');
		const metrics = [...new Set(result.forecasts.map(item => item.sensor_type))];
		const traces = metrics.map(metric => {
			const items = result.forecasts.filter(item => item.sensor_type === metric);
			return {
				x: items.map(item => item.building_name),
				y: items.map(item => item.forecast_next_hour),
				name: `${metric} historical baseline`,
				type: 'bar',
			};
		});
		if (typeof Plotly !== 'undefined') {
			Plotly.newPlot('prediction-chart', traces, {
				margin: {t: 10, r: 12, b: 85, l: 48},
				paper_bgcolor: 'transparent',
				plot_bgcolor: 'transparent',
				font: {family: 'DM Sans', color: '#6c737f'},
				xaxis: {gridcolor: '#edf0ed', tickangle: -30},
				yaxis: {gridcolor: '#edf0ed', title: 'Next-hour baseline'},
				barmode: 'group',
				legend: {orientation: 'h', y: 1.12},
			}, {displayModeBar: false, responsive: true});
		}
		const rows = document.getElementById('prediction-rows');
		rows.replaceChildren();
		if (!result.forecasts.length) {
			rows.innerHTML = '<tr><td colspan="6" class="empty-state">No historical samples yet. The simulator will add readings while the campus is active.</td></tr>';
		} else {
			result.forecasts.forEach(item => {
				const row = document.createElement('tr');
				[
					item.building_name,
					item.sensor_type,
					item.forecast_next_hour,
					`${item.range_low} – ${item.range_high}`,
					item.observations,
					item.model_label,
				].forEach(value => {
					const cell = document.createElement('td');
					cell.textContent = value;
					row.append(cell);
				});
				rows.append(row);
			});
		}
		const maintenanceRows = document.getElementById('maintenance-rows');
		if (maintenanceRows) {
			maintenanceRows.replaceChildren();
			if (!result.maintenance.length) {
				maintenanceRows.innerHTML = '<tr><td colspan="5" class="empty-state">No equipment assessments are available.</td></tr>';
			} else {
				result.maintenance.forEach(item => {
					const row = document.createElement('tr');
					[
						item.name,
						item.building_name,
						item.prediction,
						`${item.probability}%`,
						item.model_source,
					].forEach(value => {
						const cell = document.createElement('td');
						cell.textContent = value;
						row.append(cell);
					});
					maintenanceRows.append(row);
				});
			}
		}
		status.textContent = `Updated ${new Date().toLocaleTimeString()} · ${result.source}`;
	} catch (error) {
		status.textContent = error.message;
	}
}

document.addEventListener('DOMContentLoaded', () => {
	document.getElementById('prediction-building').addEventListener('change', loadPredictionResults);
	document.getElementById('refresh-predictions').addEventListener('click', loadPredictionResults);
	loadPredictionResults();
});
