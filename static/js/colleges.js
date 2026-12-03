document.addEventListener('DOMContentLoaded', () => {
	const form = document.getElementById('college-search-form');
	if (!form) return;

	const input = document.getElementById('college-search');
	const status = document.getElementById('college-search-status');
	const resultsContainer = document.getElementById('college-grid');
	const emptyState = document.getElementById('college-empty-state');
	let requestId = 0;

	form.addEventListener('submit', event => {
		event.preventDefault();
		search(input.value.trim());
	});

	async function search(query) {
		const currentRequest = ++requestId;
		resultsContainer.replaceChildren();
		emptyState.hidden = true;
		if (query.length < 2) {
			status.textContent = 'Enter at least two characters to search.';
			return;
		}

		status.textContent = 'Searching the secondary institution directory…';
		try {
			const response = await fetch(`/api/colleges/search?q=${encodeURIComponent(query)}`);
			const result = await response.json();
			if (currentRequest !== requestId) return;
			if (!response.ok) throw new Error(result.error || 'College search failed.');
			if (!result.results.length) {
				status.textContent = 'No directory results. No infrastructure or sensor data was inferred.';
				emptyState.hidden = false;
				return;
			}
			status.textContent = `${result.results.length} directory result(s). These records are not independently verified.`;
			result.results.forEach(renderCollege);
		} catch (error) {
			if (currentRequest !== requestId) return;
			status.textContent = error.message;
		}
	}

	function renderCollege(college) {
		if (!/^Q[1-9]\d*$/.test(college.entity_id || '')) return;
		const card = document.createElement('article');
		card.className = 'college-card';
		const body = document.createElement('div');
		body.className = 'college-card-body';
		const title = document.createElement('h2');
		title.textContent = college.name;
		const description = document.createElement('p');
		description.className = 'college-description';
		description.textContent = college.description || 'Description unavailable in the directory.';
		const source = document.createElement('small');
		source.textContent = `Wikidata · ${college.entity_id} · not independently verified`;
		const link = document.createElement('a');
		link.className = 'college-card-footer';
		link.href = `/colleges/entity/${encodeURIComponent(college.entity_id)}`;
		link.textContent = 'View record and available data →';
		body.append(title, description, source);
		card.append(body, link);
		resultsContainer.append(card);
	}
});
