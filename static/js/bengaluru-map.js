document.addEventListener('DOMContentLoaded', () => {
  const status = document.getElementById('map-status');
  const script = document.getElementById('maplibre-script');
  if (window.maplibregl) {
    initializeBengaluruMap();
  } else if (window.maplibreFailed || !script) {
    status.textContent = 'Map library could not be loaded. Check the network connection and reload.';
  } else {
    script.addEventListener('load', initializeBengaluruMap, { once: true });
    script.addEventListener('error', () => {
      status.textContent = 'Map library could not be loaded. Check the network connection and reload.';
    }, { once: true });
  }
});

async function initializeBengaluruMap() {
  const mapElement = document.getElementById('bengaluru-map');
  const status = document.getElementById('map-status');
  const title = document.getElementById('map-selection-title');
  const address = document.getElementById('map-selection-address');
  const metricList = document.getElementById('map-college-metrics');
  const actions = document.getElementById('map-selection-actions');
  const liveStatus = document.getElementById('map-live-status');
  const defaultView = { center: [77.5946, 12.9716], zoom: 10, pitch: 48, bearing: -18 };
  if (!mapElement || !status) return;
  if (!window.maplibregl) {
    status.textContent = 'Map library could not be loaded. Check the network connection and reload.';
    return;
  }

  let map;
  try {
    const response = await fetch('/api/directory/bengaluru-colleges/map');
    const geojson = await response.json();
    if (!response.ok) throw new Error(geojson.error || `Map data request failed (${response.status}).`);
    const colleges = geojson.features.filter((feature) => feature.properties.feature_type === 'college');
    const buildings = geojson.features.filter((feature) => feature.properties.feature_type === 'building');
    const sourceData = {
      type: 'FeatureCollection',
      features: [...colleges, ...buildings],
    };
    map = new maplibregl.Map({
      container: mapElement,
      style: 'https://tiles.openfreemap.org/styles/liberty',
      center: defaultView.center,
      zoom: defaultView.zoom,
      pitch: defaultView.pitch,
      bearing: defaultView.bearing,
      maxPitch: 75,
      antialias: true,
    });
    map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), 'top-right');
    map.on('error', (event) => {
      if (event?.error) console.error('Map rendering error:', event.error);
    });
    map.on('load', () => {
      let cityBuildings3d = false;
      map.addSource('registered-colleges', { type: 'geojson', data: sourceData });
      map.addLayer({
        id: 'college-location-points',
        type: 'circle',
        source: 'registered-colleges',
        filter: ['==', ['get', 'feature_type'], 'college'],
        paint: {
          'circle-radius': ['interpolate', ['linear'], ['zoom'], 6, 5, 14, 11],
          'circle-color': '#1677e8',
          'circle-stroke-color': '#ffffff',
          'circle-stroke-width': 2,
          'circle-opacity': 0.95,
        },
      });
      map.addLayer({
        id: 'college-location-labels',
        type: 'symbol',
        source: 'registered-colleges',
        filter: ['==', ['get', 'feature_type'], 'college'],
        minzoom: 11,
        layout: {
          'text-field': ['get', 'name'],
          'text-size': 11,
          'text-offset': [0, 1.4],
          'text-font': ['Noto Sans Bold'],
          'text-allow-overlap': false,
        },
        paint: {
          'text-color': '#102e59',
          'text-halo-color': '#ffffff',
          'text-halo-width': 1.5,
        },
      });
      map.addLayer({
        id: 'verified-building-points',
        type: 'circle',
        source: 'registered-colleges',
        filter: ['==', ['get', 'feature_type'], 'building'],
        paint: {
          'circle-radius': 7,
          'circle-color': '#24a77a',
          'circle-stroke-color': '#ffffff',
          'circle-stroke-width': 2,
        },
      });

      const styleSources = map.getStyle().sources || {};
      if (styleSources.openmaptiles) {
        map.addLayer({
          id: 'city-building-extrusions',
          source: 'openmaptiles',
          'source-layer': 'building',
          type: 'fill-extrusion',
          minzoom: 14,
          paint: {
            'fill-extrusion-color': '#c5d6e8',
            'fill-extrusion-height': ['coalesce', ['get', 'render_height'], ['get', 'height'], 4],
            'fill-extrusion-base': ['coalesce', ['get', 'render_min_height'], ['get', 'min_height'], 0],
            'fill-extrusion-opacity': 0.72,
          },
        });
        cityBuildings3d = true;
      }

      const handleFeatureClick = (event) => {
        const feature = event.features?.[0];
        if (feature) showSelection(feature.properties);
      };
      map.on('click', 'college-location-points', handleFeatureClick);
      map.on('click', 'verified-building-points', handleFeatureClick);
      map.on('mouseenter', 'college-location-points', () => { map.getCanvas().style.cursor = 'pointer'; });
      map.on('mouseleave', 'college-location-points', () => { map.getCanvas().style.cursor = ''; });
      map.on('mouseenter', 'verified-building-points', () => { map.getCanvas().style.cursor = 'pointer'; });
      map.on('mouseleave', 'verified-building-points', () => { map.getCanvas().style.cursor = ''; });

      if (colleges.length) {
        const coordinates = colleges.map((feature) => feature.geometry.coordinates);
        const bounds = coordinates.reduce(
          (value, point) => value.extend(point),
          new maplibregl.LngLatBounds(coordinates[0], coordinates[0]),
        );
        map.fitBounds(bounds, { padding: 70, maxZoom: 12, duration: 0 });
      }
      const missingCoordinates = Math.max(0, (geojson.total_colleges || 0) - colleges.length);
      status.textContent = `${colleges.length} of ${geojson.total_colleges || 0} registered colleges have saved coordinates; ${buildings.length} verified campus building locations.`;
      if (missingCoordinates) status.textContent += ` ${missingCoordinates} listing(s) need source-backed coordinates.`;
      if (!cityBuildings3d) status.textContent += ' 3D city building geometry is unavailable in this map style.';
      const requestedId = Number(new URLSearchParams(window.location.search).get('college_id'));
      const requestedCollege = colleges.find((feature) => feature.properties.id === requestedId);
      if (requestedCollege) {
        showSelection(requestedCollege.properties);
        map.flyTo({ center: requestedCollege.geometry.coordinates, zoom: 15, pitch: 55 });
      }
    });
  } catch (error) {
    status.textContent = `Unable to load the Bengaluru map: ${error.message}`;
    console.error(error);
    return;
  }

  function showSelection(properties) {
    const selected = typeof properties === 'string' ? JSON.parse(properties) : properties;
    metricList.replaceChildren();
    actions.replaceChildren();
    metricList.hidden = false;
    actions.hidden = false;
    if (selected.feature_type === 'building') {
      title.textContent = selected.name || 'Verified building';
      address.textContent = `Building ${selected.id} · ${selected.campus_name || 'College campus'}`;
      const notice = document.createElement('p');
      notice.className = 'map-verification-note';
      notice.textContent = 'Verified building coordinates are available. Floor, room and device details require registered campus records.';
      metricList.append(notice);
      return;
    }

    title.textContent = selected.name || 'Registered college';
    address.textContent = selected.address || 'Address not available';
    const metrics = selected.metrics || {};
    if (liveStatus) {
      liveStatus.textContent = metrics.connected_devices
        ? `${metrics.connected_devices} authorized device connection(s) currently have fresh data.`
        : 'No Live Data Available. Awaiting an authorized campus data source.';
    }
    const values = [
      ['College ID', selected.college_id || 'Not assigned'],
      ['Buildings', metrics.buildings ?? 0],
      ['Floors', metrics.floors ?? 0],
      ['Rooms', metrics.rooms ?? 0],
      ['Equipment', metrics.equipment ?? 0],
      ['Connected devices', metrics.connected_devices ?? 0],
      ['Active alerts', metrics.alerts ?? 0],
      ['Maintenance', metrics.maintenance_status || 'No verified maintenance records'],
      ['Verification', selected.verification_status || 'Unverified'],
    ];
    for (const [label, value] of values) {
      const term = document.createElement('dt');
      term.textContent = label;
      const detail = document.createElement('dd');
      detail.textContent = String(value);
      metricList.append(term, detail);
    }
    const viewCampus = document.createElement('a');
    viewCampus.className = 'primary-button';
    viewCampus.href = selected.campus_url || '#';
    viewCampus.textContent = 'View Campus';
    actions.append(viewCampus);
    if (selected.location_source_url && /^https:\/\//i.test(selected.location_source_url)) {
      const source = document.createElement('a');
      source.href = selected.location_source_url;
      source.target = '_blank';
      source.rel = 'noopener noreferrer';
      source.textContent = 'Location source ↗';
      actions.append(source);
    }
  }

  document.querySelectorAll('[data-map-control]').forEach((button) => {
    button.addEventListener('click', () => {
      if (!map) return;
      switch (button.dataset.mapControl) {
        case 'zoom-in':
          map.zoomIn();
          break;
        case 'zoom-out':
          map.zoomOut();
          break;
        case 'rotate':
          map.easeTo({ bearing: map.getBearing() + 45, pitch: Math.max(map.getPitch(), 45), duration: 500 });
          break;
        case 'reset':
          map.easeTo({ ...defaultView, duration: 600 });
          break;
      }
    });
  });
}
