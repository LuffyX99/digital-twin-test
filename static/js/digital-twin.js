const stage = document.getElementById('campus-3d-stage');
if (stage) {
	const canvas = document.getElementById('campus-3d-canvas');
	const renderError = document.getElementById('twin-render-error');
	const connectionBadge = document.getElementById('twin-connection');
	let three;
	let OrbitControls;
	let camera;
	let controls;
	let scene;
	let renderer;
	let raycaster;
	let buildingMeshes = [];
	let campusData = window.SELECTED_CAMPUS;
	let selectedBuildingId = null;
	let fallbackTimer;
	let socket;
	let resizeObserver;
	let activeAlerts = [];

	const statusColor = {
		Normal: 0x4f9d70,
		Warning: 0xe0aa3e,
		Critical: 0xd45f58,
		Offline: 0x929b98,
	};

	function formatValue(value, unit, decimals = 0) {
		if (value === null || value === undefined || value === '') return 'Data Not Available';
		return Number.isFinite(Number(value)) ? `${Number(value).toFixed(decimals)}${unit}` : 'Data Not Available';
	}

	function setConnectionState(text, state) {
		connectionBadge.textContent = `● ${text}`;
		connectionBadge.className = `status-tag ${state}`;
	}

	function selectedBuilding() {
		return (campusData?.buildings || []).find(item => item.id === selectedBuildingId);
	}

	function renderBuildingInfo(building) {
		if (!building) return;
		const verified = building.verification_status === 'Verified';
		const simulated = building.data_classification === 'simulated_demo';
		const registrationPreview = Boolean(campusData?.registration_view);
		const canShowCampusDetails = verified || simulated || registrationPreview;
		document.getElementById('twin-building-name').textContent = building.name;
		const verification = document.getElementById('twin-verification-status');
		verification.textContent = building.verification_status || 'Information Pending';
		verification.className = `status-tag ${verified ? 'good' : 'warning'}`;
		document.getElementById('twin-building-status').textContent = `● ${building.status}`;
		document.getElementById('twin-building-status').className = `status-tag ${building.status === 'Normal' ? 'good' : ['Critical', 'Warning'].includes(building.status) ? building.status.toLowerCase() : 'warning'}`;
		document.getElementById('twin-building-meta').textContent = verified
			? `${building.category || 'Campus facility'} · ${building.floors ?? 'Information Not Available'} floors · capacity ${building.capacity ?? 'Information Not Available'}`
			: 'Illustrative building geometry · verified campus details are not available.';
		if (registrationPreview) {
			document.getElementById('twin-building-meta').textContent = `${building.category || 'Information Pending'} · ${building.registration_status || 'Partially Registered'} · ${campusData.layout_note || 'Illustrative layout'}`;
		}
		document.getElementById('twin-classrooms').textContent = registrationPreview
			? (building.room_count ? `${building.room_count} Registered` : 'Not Registered')
			: canShowCampusDetails ? (building.classrooms ?? 'Information Pending') : 'Information Pending';
		document.getElementById('twin-floors').textContent = registrationPreview
			? (building.floor_names?.length ? `${building.floors}: ${building.floor_names.join(', ')}` : 'Information Pending')
			: canShowCampusDetails ? (building.floors ?? 'Information Pending') : 'Information Pending';
		document.getElementById('twin-equipment').textContent = registrationPreview
			? (building.equipment_count ? `${building.equipment_count} Registered` : 'Not Registered')
			: 'Information Pending';
		document.getElementById('twin-occupancy').textContent = canShowCampusDetails && building.occupancy !== null && building.occupancy !== undefined
			? `${building.occupancy} people (${building.occupancy_percent ?? 'Data Not Available'}%)${simulated ? ' · DEMO' : ''}`
			: 'Data Not Available';
		document.getElementById('twin-temperature').textContent = formatValue(building.temperature, '°C', 1);
		document.getElementById('twin-humidity').textContent = formatValue(building.humidity, '%');
		document.getElementById('twin-electricity').textContent = formatValue(building.electricity, ' kWh', 1);
		document.getElementById('twin-water').textContent = formatValue(building.water, ' L', 1);
		document.getElementById('twin-air-quality').textContent = formatValue(building.air_quality, ' AQI');
		document.getElementById('twin-sensor-state').textContent = building.sensor_count
			? `${building.online_sensors || 0}/${building.sensor_count} authorized sensors online · ${building.data_source || 'Unavailable Data'}`
			: (building.data_source || 'LIVE DATA SOURCE NOT CONNECTED');
		document.getElementById('twin-last-updated').textContent = building.updated_at ? `Updated ${new Date(building.updated_at).toLocaleTimeString()}` : 'No sensor timestamp';
		document.getElementById('twin-building-link').href = `/building/${building.id}`;
		renderInfrastructureRecords(building);
		renderClassroomTelemetry(building.classroom_details || []);
	}

	function renderInfrastructureRecords(building) {
		const list = document.getElementById('twin-infrastructure-list');
		list.replaceChildren();
		const rows = [
			['Floors', building.floor_records || [], item => `${item.name || 'Information Pending'} · ${item.floor_number === undefined ? 'Floor number pending' : `Floor ${item.floor_number}`}`],
			['Rooms', building.rooms || [], item => `${item.name || 'Information Pending'} · ${item.room_type || 'Information Pending'}`],
			['Equipment', building.equipment || [], item => `${item.name || 'Information Pending'} · ${item.equipment_type || 'Information Pending'}`],
		];
		for (const [label, records, describe] of rows) {
			const row = document.createElement('p');
			row.className = 'muted';
			const value = records.length ? records.map(describe).join('; ')
				: label === 'Rooms' ? 'Rooms Not Registered'
					: label === 'Equipment' ? 'Equipment Not Registered' : 'Information Pending';
			row.textContent = `${label}: ${value}`;
			list.append(row);
		}
	}

	function renderClassroomTelemetry(classrooms) {
		const list = document.getElementById('twin-classroom-list');
		list.replaceChildren();
		if (!classrooms.length) {
			const empty = document.createElement('p');
			empty.className = 'muted';
			empty.textContent = 'No classroom sensor data is available for this building.';
			list.append(empty);
			return;
		}
		classrooms.forEach(classroom => {
			const card = document.createElement('article');
			card.className = 'twin-classroom';
			const title = document.createElement('strong');
			title.textContent = classroom.name;
			const devices = document.createElement('small');
			const state = value => value === true ? 'ON' : value === false ? 'OFF' : 'Unknown';
			devices.textContent = `Fan ${state(classroom.fans_on)} · Light ${state(classroom.lights_on)} · Projector ${state(classroom.projector_on)}`;
			const readings = document.createElement('small');
			readings.textContent = `Occupancy ${classroom.occupancy ?? 'Data Not Available'}/${classroom.capacity ?? 'Data Not Available'} · ${formatValue(classroom.temperature, '°C', 1)} · ${formatValue(classroom.humidity, '%')} humidity · ${formatValue(classroom.water_usage, ' L', 1)} water`;
			const source = document.createElement('small');
			source.className = 'twin-classroom-source';
			source.textContent = `${classroom.data_source || 'Unavailable Data'}${classroom.updated_at ? ` · ${new Date(classroom.updated_at).toLocaleTimeString()}` : ''}`;
			card.append(title, devices, readings, source);
			list.append(card);
		});
	}

	function renderAlerts(alerts) {
		const list = document.getElementById('twin-alert-list');
		list.replaceChildren();
		activeAlerts = alerts.filter(alert => alert.status === 'Open').slice(0, 5);
		if (!activeAlerts.length) {
			const empty = document.createElement('p');
			empty.className = 'muted';
			empty.textContent = 'No active sensor alerts for this campus.';
			list.append(empty);
			return;
		}
		activeAlerts.forEach(alert => {
			const item = document.createElement('article');
			item.className = `twin-alert twin-alert-${(alert.severity || 'warning').toLowerCase()}`;
			if (alert.id) item.dataset.alertId = alert.id;
			const message = document.createElement('strong');
			message.textContent = alert.message || 'Campus sensor alert';
			const details = document.createElement('small');
			details.textContent = `${alert.room_name || alert.building_name || 'Campus'} · ${alert.data_source || 'Source unavailable'}${alert.created_at ? ` · ${new Date(alert.created_at).toLocaleTimeString()}` : ''}`;
			item.append(message, details);
			list.append(item);
		});
	}

	function addBox(group, x, y, z, width, height, depth, material) {
		const mesh = new three.Mesh(new three.BoxGeometry(width, height, depth), material);
		mesh.position.set(x, y, z);
		mesh.castShadow = true;
		mesh.receiveShadow = true;
		group.add(mesh);
		return mesh;
	}

	function makeLabel(text) {
		const labelCanvas = document.createElement('canvas');
		const context = labelCanvas.getContext('2d');
		labelCanvas.width = 512;
		labelCanvas.height = 96;
		const isDemo = campusData?.campus?.demo_seed_key === 'smart-campus-demo-v1';
		context.fillStyle = isDemo ? 'rgba(7,22,44,.96)' : 'rgba(255,255,255,.94)';
		context.roundRect(4, 4, 504, 88, 16);
		context.fill();
		context.fillStyle = isDemo ? '#d9edff' : '#26352d';
		context.font = '600 34px Arial';
		context.textAlign = 'center';
		context.textBaseline = 'middle';
		context.fillText(text, 256, 48, 480);
		const texture = new three.CanvasTexture(labelCanvas);
		const material = new three.SpriteMaterial({ map: texture, transparent: true, depthTest: false });
		const sprite = new three.Sprite(material);
		sprite.scale.set(4.5, 0.85, 1);
		return sprite;
	}

	function makeBuilding(building, index) {
		const group = new three.Group();
		group.userData.building = building;
		const height = Math.max(1.7, Math.min(5.5, (building.floors || 2) * 0.72));
		const width = 2.45 + Math.min(0.9, (building.capacity || 120) / 1000);
		const depth = 1.8 + Math.min(0.6, (building.capacity || 120) / 1400);
		const isDemo = campusData?.campus?.demo_seed_key === 'smart-campus-demo-v1';
		const baseMaterial = new three.MeshStandardMaterial({
			color: isDemo ? 0x1265b8 : statusColor[building.status] || statusColor.Offline,
			roughness: 0.55,
			emissive: isDemo ? 0x062448 : 0x000000,
		});
		const glassMaterial = new three.MeshStandardMaterial({ color: isDemo ? 0x42b8ff : 0xb9d6d3, roughness: 0.35, metalness: 0.12 });
		const roofMaterial = new three.MeshStandardMaterial({ color: isDemo ? 0x174a80 : 0xe8e5db, roughness: 0.8 });

		addBox(group, 0, height / 2, 0, width, height, depth, baseMaterial);
		addBox(group, 0, height + 0.08, 0, width + 0.16, 0.18, depth + 0.16, roofMaterial);
		addBox(group, 0, 0.22, depth / 2 + 0.035, Math.min(1.05, width * 0.42), 0.65, 0.09, glassMaterial);
		const floorCount = Math.max(1, Math.min(8, building.floors || (campusData?.registration_view ? 1 : 2)));
		for (let floor = 0; floor < floorCount; floor += 1) {
			const y = 0.55 + floor * (height / floorCount);
			const windowCount = Math.max(2, Math.floor(width / 0.48));
			for (let windowIndex = 0; windowIndex < windowCount; windowIndex += 1) {
				const x = -width / 2 + (windowIndex + 0.5) * width / windowCount;
				addBox(group, x, y, depth / 2 + 0.035, 0.22, 0.19, 0.07, glassMaterial);
			}
			for (let side = -1; side <= 1; side += 2) {
				addBox(group, side * (width / 2 + 0.035), y, 0, 0.07, 0.19, 0.22, glassMaterial);
			}
		}
		const label = makeLabel(building.name);
		label.position.set(0, height + 0.95, 0);
		group.add(label);
		const x = ((Number(building.map_x) || 50) - 38) * 0.52;
		const z = ((Number(building.map_y) || 50) - 45) * 0.5;
		group.position.set(x, 0, z);
		group.userData.buildingIndex = index;
		scene.add(group);
		buildingMeshes.push(group);
	}

	function makeTree(x, z, scale = 1) {
		const tree = new three.Group();
		const trunk = new three.Mesh(
			new three.CylinderGeometry(0.07 * scale, 0.11 * scale, 0.72 * scale, 7),
			new three.MeshStandardMaterial({ color: 0x806344 }),
		);
		trunk.position.y = 0.36 * scale;
		tree.add(trunk);
		const crown = new three.Mesh(
			new three.ConeGeometry(0.43 * scale, 1.05 * scale, 8),
			new three.MeshStandardMaterial({ color: 0x49845a, roughness: 0.9 }),
		);
		crown.position.y = 1.02 * scale;
		crown.castShadow = true;
		tree.add(crown);
		tree.position.set(x, 0, z);
		scene.add(tree);
	}

	function buildCampus() {
		const isDemo = campusData?.campus?.demo_seed_key === 'smart-campus-demo-v1';
		scene.children.slice().filter(child => !child.isLight).forEach(child => scene.remove(child));
		buildingMeshes = [];
		const ground = new three.Mesh(
			new three.PlaneGeometry(58, 52),
			new three.MeshStandardMaterial({ color: isDemo ? 0x0b1c34 : 0xb7d2ad, roughness: 1 }),
		);
		ground.rotation.x = -Math.PI / 2;
		ground.position.y = -0.07;
		ground.receiveShadow = true;
		scene.add(ground);

		const roadMaterial = new three.MeshStandardMaterial({ color: isDemo ? 0x102c4d : 0x65716d, roughness: 0.95 });
		const pathMaterial = new three.MeshStandardMaterial({ color: isDemo ? 0x1b4772 : 0xe0dccd, roughness: 1 });
		function groundStrip(x, z, width, depth, material) {
			const strip = new three.Mesh(new three.PlaneGeometry(width, depth), material);
			strip.rotation.x = -Math.PI / 2;
			strip.position.set(x, -0.025, z);
			scene.add(strip);
		}
		groundStrip(0, 0, 3.2, 54, roadMaterial);
		groundStrip(0, 0, 58, 2.5, roadMaterial);
		groundStrip(0, 0, 1.25, 54, pathMaterial);
		groundStrip(0, 0, 58, 0.8, pathMaterial);
		groundStrip(-12, 9.5, 11, 6, roadMaterial);
		groundStrip(-12, 9.5, 9, 0.18, pathMaterial);
		groundStrip(12, -9.5, 10, 4.5, pathMaterial);

		const buildings = campusData?.buildings || [];
		buildings.forEach(makeBuilding);
		renderBuildingCards();
		for (let i = 0; i < 68; i += 1) {
			const angle = i * 2.399963;
			const radius = 15 + (i % 7) * 1.35;
			const x = Math.cos(angle) * radius;
			const z = Math.sin(angle) * radius * 0.77;
			if (buildings.some(item => {
				const bx = ((Number(item.map_x) || 50) - 38) * 0.52;
				const bz = ((Number(item.map_y) || 50) - 45) * 0.5;
				return Math.abs(bx - x) < 2.4 && Math.abs(bz - z) < 2.2;
			})) continue;
			makeTree(x, z, 0.7 + (i % 4) * 0.12);
		}
		const parking = new three.Mesh(
			new three.BoxGeometry(8, 0.04, 4.4),
			new three.MeshStandardMaterial({ color: 0x89938f, roughness: 1 }),
		);
		parking.position.set(17, 0, 12);
		scene.add(parking);
		for (let i = 0; i < 5; i += 1) {
			const line = new three.Mesh(
				new three.BoxGeometry(0.07, 0.05, 3.4),
				new three.MeshStandardMaterial({ color: 0xf2eee3 }),
			);
			line.position.set(14 + i * 1.5, 0.04, 12);
			scene.add(line);
		}
		document.getElementById('twin-title').textContent = `${campusData?.campus?.name || 'Campus'} · 3D digital twin`;
		renderBuildingList();
		updateBuildingStates();
	}

	function renderBuildingCards() {
		const container = document.getElementById('twin-buildings');
		if (!container) return;
		container.replaceChildren();
		(campusData?.buildings || []).forEach(building => {
			const button = document.createElement('button');
			button.type = 'button';
			button.className = `twin-building status-${String(building.status || 'Unknown').toLowerCase()}`;
			button.dataset.buildingId = building.id;
			button.dataset.status = building.status || 'Unknown';
			const initials = document.createElement('span');
			initials.textContent = building.name.slice(0, 2);
			const title = document.createElement('strong');
			title.textContent = building.name;
			const detail = document.createElement('small');
			detail.textContent = building.registration_status || building.verification_status || building.data_source || 'Information Pending';
			button.append(initials, title, detail);
			button.addEventListener('click', () => selectBuilding(building.id));
			container.append(button);
		});
	}

	function renderBuildingList() {
		const list = document.getElementById('twin-building-list');
		list.replaceChildren();
		(campusData?.buildings || []).forEach(building => {
			const button = document.createElement('button');
			button.type = 'button';
			button.className = 'twin-list-item';
			button.dataset.buildingId = building.id;
			const marker = document.createElement('i');
			marker.className = `dot ${building.status.toLowerCase()}`;
			const name = document.createElement('span');
			name.textContent = building.name;
			const status = document.createElement('small');
			status.textContent = building.status;
			button.append(marker, name, status);
			button.addEventListener('click', () => selectBuilding(building.id));
			list.append(button);
		});
		filterBuildings();
	}

	function updateBuildingStates() {
		buildingMeshes.forEach(group => {
			const building = (campusData?.buildings || []).find(item => item.id === group.userData.building.id);
			if (!building) return;
			group.userData.building = building;
			const body = group.children.find(child => child.geometry?.type === 'BoxGeometry');
			if (body) body.material.color.setHex(statusColor[building.status] || statusColor.Offline);
			const listItem = document.querySelector(`.twin-list-item[data-building-id="${building.id}"]`);
			if (listItem) {
				listItem.querySelector('i').className = `dot ${building.status.toLowerCase()}`;
				listItem.querySelector('small').textContent = building.status;
			}
			const card = document.querySelector(`.twin-building[data-building-id="${building.id}"]`);
			if (card) {
				card.dataset.status = building.status;
				card.className = `twin-building status-${building.status.toLowerCase()}`;
				card.querySelector('small').textContent = `Illustrative geometry · ${building.data_source || 'Unavailable Data'}`;
			}
		});
		if (selectedBuildingId !== null) renderBuildingInfo(selectedBuilding());
	}

	function filterBuildings() {
		const query = document.getElementById('building-search').value.trim().toLowerCase();
		document.querySelectorAll('.twin-list-item').forEach(button => {
			button.hidden = !button.textContent.toLowerCase().includes(query);
		});
		buildingMeshes.forEach(group => {
			group.visible = !query || group.userData.building.name.toLowerCase().includes(query);
		});
	}

	function selectBuilding(buildingId) {
		const building = (campusData?.buildings || []).find(item => item.id === Number(buildingId));
		const group = buildingMeshes.find(item => item.userData.building.id === Number(buildingId));
		console.debug('[campus-click] selection callback', {
			buildingId,
			matchedBuilding: Boolean(building),
			matchedMesh: Boolean(group),
			name: building?.name,
		});
		if (!building || !group) return;
		selectedBuildingId = building.id;
		renderBuildingInfo(building);
		console.debug('[campus-click] details rendered', {
			selectedId: selectedBuildingId,
			panelName: document.getElementById('twin-building-name')?.textContent,
		});
		const priorTarget = controls.target.clone();
		const target = group.position.clone();
		target.y = 0;
		camera.position.add(target.clone().sub(priorTarget));
		controls.target.copy(target);
		document.querySelectorAll('.twin-list-item').forEach(item => item.classList.toggle('selected', Number(item.dataset.buildingId) === building.id));
	}

	function applySnapshot(snapshot) {
		if (!snapshot || !Array.isArray(snapshot.buildings)) return;
		const previousIds = (campusData?.buildings || []).map(item => item.id).join(',');
		const incomingIds = snapshot.buildings.map(item => item.id).join(',');
		campusData = snapshot;
		if (previousIds !== incomingIds) {
			if (selectedBuildingId !== null && !snapshot.buildings.some(item => item.id === selectedBuildingId)) selectedBuildingId = null;
			buildCampus();
		} else {
			updateBuildingStates();
			renderBuildingCards();
		}
		const simulated = snapshot.data_source_status === 'DEMO / SIMULATED';
		const connected = snapshot.data_source_status === 'Connected'
			|| (snapshot.buildings || []).some(building => building.online_sensors > 0);
		setConnectionState(
			simulated
				? 'DEMO / SIMULATED · no physical sensor connection'
				: connected ? 'Authorized sensor data connected' : 'LIVE DATA SOURCE NOT CONNECTED',
			simulated ? 'warning' : connected ? 'good' : 'warning',
		);
	}

	async function refreshSnapshot() {
		const campusId = campusData?.campus?.id;
		if (!campusId) return;
		try {
			const twinEndpoint = window.IS_ADMINISTRATOR && campusData?.registration_view
				? `/api/admin/campuses/${campusId}/twin`
				: `/api/campuses/${campusId}/twin`;
			const response = await fetch(twinEndpoint, { credentials: 'same-origin' });
			if (!response.ok) throw new Error(`Campus telemetry request failed (${response.status}).`);
			applySnapshot(await response.json());
			const alertsResponse = await fetch(`/api/campuses/${campusId}/alerts`, { credentials: 'same-origin' });
			if (!alertsResponse.ok) throw new Error(`Campus alert request failed (${alertsResponse.status}).`);
			renderAlerts(await alertsResponse.json());
		} catch (error) {
			console.error('Unable to refresh campus twin data.', error);
			setConnectionState('Data unavailable', 'critical');
		}
	}

	function startRestFallback() {
		setConnectionState('REST status check', 'warning');
		if (!fallbackTimer) {
			refreshSnapshot();
			fallbackTimer = window.setInterval(refreshSnapshot, 8000);
		}
	}

	function subscribeToLiveData() {
		if (typeof window.io !== 'function') {
			startRestFallback();
			return;
		}
		socket = window.io({ transports: ['websocket', 'polling'] });
		socket.on('connect', () => {
			if (fallbackTimer) {
				window.clearInterval(fallbackTimer);
				fallbackTimer = null;
			}
			setConnectionState('Socket connected · sensor status pending', 'warning');
			if (campusData?.campus?.id) socket.emit('subscribe_campus', { campus_id: campusData.campus.id });
		});
		socket.on('campus_twin_snapshot', snapshot => {
			if (window.IS_ADMINISTRATOR && campusData?.registration_view) refreshSnapshot();
			else applySnapshot(snapshot);
		});
		socket.on('campus_stats_updated', update => {
			if (Number(update?.campus_id) === Number(campusData?.campus?.id)) refreshSnapshot();
		});
		socket.on('demo_campus_updated', update => {
			if (Number(update.campus_id) === Number(campusData?.campus?.id)) refreshSnapshot();
		});
		socket.on('campus_notification', alert => {
			const belongsToCampus = !alert.building_id
				|| (campusData?.buildings || []).some(building => building.id === alert.building_id);
			if (alert.status !== 'Open' || !belongsToCampus) return;
			const isDuplicate = activeAlerts.some(item => (
				alert.id && item.id ? item.id === alert.id : item.message === alert.message
			));
			if (!isDuplicate) renderAlerts([alert, ...activeAlerts]);
		});
		socket.on('disconnect', () => {
			setConnectionState('Reconnecting', 'warning');
			startRestFallback();
		});
		socket.on('connect_error', () => {
			startRestFallback();
		});
	}

	function configureScene() {
		const isDemo = campusData?.campus?.demo_seed_key === 'smart-campus-demo-v1';
		scene = new three.Scene();
		scene.background = new three.Color(isDemo ? 0x07152a : 0xeaf0e8);
		scene.fog = new three.Fog(isDemo ? 0x07152a : 0xeaf0e8, 42, 85);
		camera = new three.PerspectiveCamera(42, 1, 0.1, 180);
		camera.position.set(26, 29, 34);
		const context = canvas.getContext('webgl2', { antialias: true, alpha: false });
		if (!context) {
			throw new Error('WebGL 2 could not be created. Enable hardware acceleration or update your graphics driver.');
		}
		renderer = new three.WebGLRenderer({ canvas, context, antialias: true, alpha: false });
		renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
		renderer.shadowMap.enabled = true;
		renderer.shadowMap.type = three.PCFSoftShadowMap;
		renderer.outputColorSpace = three.SRGBColorSpace;
		scene.add(new three.HemisphereLight(0xffffff, 0x667858, 2.1));
		const sunlight = new three.DirectionalLight(0xffffff, 2.3);
		sunlight.position.set(-16, 32, 18);
		sunlight.castShadow = true;
		sunlight.shadow.mapSize.set(2048, 2048);
		scene.add(sunlight);
		controls = new OrbitControls(camera, renderer.domElement);
		controls.enableDamping = true;
		controls.dampingFactor = 0.07;
		controls.minDistance = 11;
		controls.maxDistance = 68;
		controls.maxPolarAngle = Math.PI / 2.05;
		raycaster = new three.Raycaster();
		buildCampus();
		resizeRenderer();
		renderer.setAnimationLoop(() => {
			controls.update();
			renderer.render(scene, camera);
		});
	}

	function resizeRenderer() {
		if (!renderer || !camera) return;
		const bounds = stage.getBoundingClientRect();
		if (!bounds.width || !bounds.height) return;
		camera.aspect = bounds.width / bounds.height;
		camera.updateProjectionMatrix();
		renderer.setSize(bounds.width, bounds.height, false);
	}

	function initializeEvents() {
		console.debug('[campus-click] listener initialized', {
			canvas: canvas?.id,
			buildingMeshCount: buildingMeshes.length,
			buildingIds: buildingMeshes.map(group => group.userData.building.id),
		});
		canvas.addEventListener('click', event => {
			const bounds = canvas.getBoundingClientRect();
			const pointer = new three.Vector2(
				((event.clientX - bounds.left) / bounds.width) * 2 - 1,
				-((event.clientY - bounds.top) / bounds.height) * 2 + 1,
			);
			console.debug('[campus-click] canvas click', {
				target: event.target?.id || event.target?.tagName,
				client: [event.clientX, event.clientY],
				canvasBounds: [bounds.left, bounds.top, bounds.width, bounds.height],
				ndc: [pointer.x, pointer.y],
			});
			raycaster.setFromCamera(pointer, camera);
			const hits = raycaster.intersectObjects(buildingMeshes, true);
			console.debug('[campus-click] raycast', {
				hitCount: hits.length,
				firstObject: hits[0]?.object?.name || hits[0]?.object?.type,
				distance: hits[0]?.distance,
			});
			if (!hits.length) return;
			let group = hits[0].object;
			while (group && !group.userData.building) group = group.parent;
			console.debug('[campus-click] hit building', {
				found: Boolean(group?.userData.building),
				buildingId: group?.userData.building?.id,
				buildingName: group?.userData.building?.name,
			});
			if (group?.userData.building) selectBuilding(group.userData.building.id);
		});
		document.getElementById('building-search').addEventListener('input', filterBuildings);
		document.getElementById('zoom-in').addEventListener('click', () => { camera.position.multiplyScalar(0.82); });
		document.getElementById('zoom-out').addEventListener('click', () => { camera.position.multiplyScalar(1.22); });
		document.getElementById('reset-camera').addEventListener('click', () => {
			camera.position.set(26, 29, 34);
			controls.target.set(0, 0, 0);
			controls.update();
		});
		document.getElementById('fullscreen-campus').addEventListener('click', async () => {
			if (!document.fullscreenElement) await stage.requestFullscreen();
			else await document.exitFullscreen();
			window.setTimeout(resizeRenderer, 80);
		});
		window.addEventListener('resize', resizeRenderer);
		document.addEventListener('fullscreenchange', resizeRenderer);
		if ('ResizeObserver' in window) {
			resizeObserver = new ResizeObserver(resizeRenderer);
			resizeObserver.observe(stage);
		}
		document.querySelectorAll('.twin-building[data-building-id]').forEach(card => {
			card.addEventListener('click', () => selectBuilding(card.dataset.buildingId));
		});
		window.addEventListener('campus:selected', async event => {
			campusData = event.detail;
			if (window.IS_ADMINISTRATOR && campusData?.campus?.id) {
				try {
					const response = await fetch(`/api/admin/campuses/${campusData.campus.id}/twin`, { credentials: 'same-origin' });
					if (response.ok) campusData = await response.json();
				} catch (error) {
					console.error('Unable to load registered campus records.', error);
				}
			}
			selectedBuildingId = null;
			buildCampus();
			renderAlerts([]);
			if (socket?.connected) socket.emit('subscribe_campus', { campus_id: campusData?.campus?.id });
		});
	}

	async function start() {
		try {
			three = await import('three');
			({ OrbitControls } = await import('three/addons/controls/OrbitControls.js'));
			configureScene();
			initializeEvents();
			subscribeToLiveData();
			if (campusData?.buildings?.length) selectBuilding(campusData.buildings[0].id);
			else await refreshSnapshot();
			renderError.hidden = true;
		} catch (error) {
			renderError.textContent = error.message.includes('WebGL 2')
				? `3D campus rendering is unavailable: ${error.message}`
				: `The 3D campus could not be initialized. Check your connection to the Three.js library and reload. Details: ${error.message}`;
			renderError.hidden = false;
			setConnectionState('3D unavailable', 'critical');
			console.error('Unable to initialize the 3D campus view.', error);
		}
	}

	start();
}
