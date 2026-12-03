function academicFeedback(form, message, isError = false) {
	const feedback = form.querySelector('.form-feedback');
	if (!feedback) return;
	feedback.textContent = message;
	feedback.classList.toggle('error-feedback', isError);
}

async function submitAcademicForm(form, url, method, payload) {
	const response = await fetch(url, {
		method,
		headers: {'Content-Type': 'application/json'},
		body: JSON.stringify(payload),
	});
	const result = await response.json().catch(() => ({}));
	if (!response.ok) throw new Error(result.error || `Request failed (${response.status}).`);
	return result;
}

function renderAcademicChart(elementId, semesters, title) {
	const element = document.getElementById(elementId);
	if (!element) return;
	window.whenPlotlyReady(Plotly => {
		if (!Plotly) {
			element.textContent = 'Chart unavailable — the chart library could not be loaded.';
			return;
		}
		Plotly.newPlot(element, [{
			x: semesters.map(item => `Semester ${item.semester}`),
			y: semesters.map(item => item.percentage),
			type: 'bar',
			marker: {color: '#2d8cff', line: {color: '#66b6ff', width: 1}},
			hovertemplate: '%{y}%<extra></extra>',
		}], {
			title: {text: title, font: {size: 12, color: '#b7c9e8'}},
			margin: {t: 34, r: 12, b: 42, l: 38},
			paper_bgcolor: 'transparent',
			plot_bgcolor: 'transparent',
			font: {family: 'Inter, Arial, sans-serif', color: '#91a5c4', size: 10},
			xaxis: {gridcolor: 'rgba(125,155,204,.12)', zeroline: false},
			yaxis: {range: [0, 100], ticksuffix: '%', gridcolor: 'rgba(125,155,204,.12)', zeroline: false},
		}, {displayModeBar: false, responsive: true});
	});
}

async function refreshAcademicDashboard() {
	const endpoint = '/api/academic/faculty/dashboard';
	const response = await fetch(endpoint);
	const data = await response.json().catch(() => ({}));
	if (!response.ok) throw new Error(data.error || `Academic dashboard failed (${response.status}).`);

	for (const [key, value] of Object.entries(data.summary)) {
		const element = document.querySelector(`[data-faculty-stat="${key}"]`);
		if (element && Number.isFinite(value)) element.textContent = String(value);
	}
	renderAcademicChart('faculty-performance-chart', data.class_performance, 'Semester-wise class results');
	const updated = document.getElementById('academic-dashboard-updated');
	if (updated) updated.textContent = `Database refreshed · ${new Date().toLocaleTimeString()}`;
}

document.addEventListener('DOMContentLoaded', () => {
	const facultyChart = window.ACADEMIC_DASHBOARD?.class_performance;
	if (window.CURRENT_ROLE === 'Faculty' && facultyChart) {
		renderAcademicChart('faculty-performance-chart', facultyChart, 'Semester-wise class results');
	}

	document.querySelectorAll('[data-attendance-form]').forEach(form => {
		form.addEventListener('submit', async event => {
			event.preventDefault();
			const records = Array.from(form.querySelectorAll('[data-student-id]'), input => ({
				student_id: Number(input.dataset.studentId),
				status: input.value,
			}));
			try {
				const result = await submitAcademicForm(
					form,
					`/api/academic/faculty/classes/${encodeURIComponent(form.dataset.classId)}/attendance`,
					'POST',
					{records},
				);
				academicFeedback(form, `Attendance saved for ${result.session_date}.`);
				await refreshAcademicDashboard();
			} catch (error) {
				academicFeedback(form, error.message, true);
			}
		});
	});

	document.querySelectorAll('.suggestion-form').forEach(form => {
		form.addEventListener('submit', async event => {
			event.preventDefault();
			const message = new FormData(form).get('message');
			try {
				await submitAcademicForm(
					form,
					`/api/academic/faculty/students/${encodeURIComponent(form.dataset.studentId)}/suggestions`,
					'POST',
					{message, category: 'Academic'},
				);
				academicFeedback(form, 'Guidance saved for the student.');
				form.reset();
			} catch (error) {
				academicFeedback(form, error.message, true);
			}
		});
	});

	const assignmentForm = document.getElementById('faculty-assignment-form');
	if (assignmentForm) {
		assignmentForm.addEventListener('submit', async event => {
			event.preventDefault();
			const values = Object.fromEntries(new FormData(assignmentForm));
			try {
				const dueDate = new Date(values.due_at);
				if (Number.isNaN(dueDate.getTime())) throw new Error('Choose a valid assignment due date.');
				values.due_at = dueDate.toISOString();
				await submitAcademicForm(
					assignmentForm,
					`/api/academic/faculty/classes/${encodeURIComponent(values.class_id)}/assignments`,
					'POST',
					values,
				);
				academicFeedback(assignmentForm, 'Assignment created and saved.');
				assignmentForm.reset();
				await refreshAcademicDashboard();
			} catch (error) {
				academicFeedback(assignmentForm, error.message, true);
			}
		});
	}

	const announcementForm = document.getElementById('faculty-announcement-form');
	if (announcementForm) {
		announcementForm.addEventListener('submit', async event => {
			event.preventDefault();
			const message = new FormData(announcementForm).get('message');
			try {
				await submitAcademicForm(
					announcementForm,
					'/api/academic/faculty/announcements',
					'POST',
					{message},
				);
				academicFeedback(announcementForm, 'Announcement sent to students.');
				announcementForm.reset();
			} catch (error) {
				academicFeedback(announcementForm, error.message, true);
			}
		});
	}

	if (document.querySelector('.academic-dashboard')) {
		refreshAcademicDashboard().catch(error => {
			const updated = document.getElementById('academic-dashboard-updated');
			if (updated) updated.textContent = `Unable to refresh academic data: ${error.message}`;
			console.error(error);
		});
		window.setInterval(() => {
			refreshAcademicDashboard().catch(error => console.error(error));
		}, 20000);
	}
});
