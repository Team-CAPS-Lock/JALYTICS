import { useEffect, useRef, useState } from 'react';
import { MapContainer, TileLayer, GeoJSON, useMap } from 'react-leaflet';
import L from 'leaflet';
import { GEO, loadGeo } from './api.js';
import { LEVELS, norm, esc, color, paint, tip } from './lib.js';

// Zoom to the loaded boundaries
function FitBounds({ features }) {
  const map = useMap();
  useEffect(() => {
    if (features.length) map.fitBounds(L.geoJSON(features).getBounds());
  }, [features, map]);
  return null;
}

export default function MapView({ path, stats, metric, limits, basemap, onRegion }) {
  const level = LEVELS[path.length], cfg = GEO[level], parent = path.at(-1);
  const [features, setFeatures] = useState([]);
  const shapes = useRef({});          // normalised name -> Leaflet layer
  const click = useRef(onRegion);     // always call the latest handler
  click.current = onRegion;

  // Load boundaries for this level (only children of the selected parent)
  useEffect(() => {
    let live = true;
    loadGeo(level).then(geo => {
      if (!live) return;
      shapes.current = {};
      setFeatures(parent ? geo.features.filter(f => norm(f.properties[cfg.parent]) === norm(parent.name)) : geo.features);
    });
    return () => { live = false; };
  }, [level, parent?.name]);

  // Recolour regions and refresh tooltips whenever stats or the metric change (no re-streaming)
  useEffect(() => {
    Object.values(stats).forEach(d => {
      shapes.current[norm(d.name)]?.setStyle({ fillColor: paint(d, metric) }).setTooltipContent(tip(d, limits));
    });
  }, [stats, metric, limits, features]);

  return (
    <MapContainer id="map" center={[22, 80]} zoom={5} zoomSnap={0.25}>
      {basemap && <TileLayer url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" attribution="© OpenStreetMap" />}
      <GeoJSON
        key={level + '/' + (parent?.name ?? '') + '/' + features.length}
        data={{ type: 'FeatureCollection', features }}
        style={{ color: '#fff', weight: 1, fillColor: color(), fillOpacity: 0.85 }}
        onEachFeature={(f, l) => {
          const name = f.properties[cfg.name];
          shapes.current[norm(name)] = l;
          l.bindTooltip(esc(name), { sticky: true });
          l.on('click', () => click.current(name));
        }}
      />
      <FitBounds features={features} />
    </MapContainer>
  );
}
