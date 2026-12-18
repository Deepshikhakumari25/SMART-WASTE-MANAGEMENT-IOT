import {
  Crosshair,
  Info,
  Layers,
  List as ListIcon,
  Map as MapIcon,
  MapPin,
  RefreshCw,
} from 'lucide-react';
import { useEffect, useMemo } from 'react';
import type { LatLngExpression } from 'leaflet';
import {
  CircleMarker,
  MapContainer,
  Polyline,
  Popup,
  TileLayer,
  Tooltip,
  useMap,
} from 'react-leaflet';
import { Link, useSearchParams } from 'react-router-dom';
import 'leaflet/dist/leaflet.css';
import type { Bin } from '../api/types';
import { getRoute, listBins } from '../api/endpoints';
import { DataModeBanner } from '../components/DataModeBadge';
import { PageHeader } from '../components/PageHeader';
import {
  EmptyState,
  ErrorState,
  LoadingState,
  Notice,
  RefreshIcon,
} from '../components/StateViews';
import { StatusBadge } from '../components/StatusBadge';
import { useSettings } from '../context/SettingsContext';
import { useResource } from '../hooks/useResource';
import { routeCenter, routeStopPoints } from '../utils/routeMap';
import {
  SEVERITY_RANK,
  STATUS_COLORS,
  STATUS_META,
  STATUS_ORDER,
  formatDateTime,
  formatPercent,
  formatRelativeTime,
  pluralize,
  sourceLabel,
} from '../utils/format';

// Demonstration city centre (Bengaluru) used when there are no bins to average.
const FALLBACK_CENTER: LatLngExpression = [12.9716, 77.5946];
const TILE_URL = 'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png';
const TILE_ATTRIBUTION =
  '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a> contributors';

interface MapFocusProps {
  latitude: number | null;
  longitude: number | null;
  zoom: number;
}

/** Imperatively pans the Leaflet map when the selected bin changes. */
function MapFocus({ latitude, longitude, zoom }: MapFocusProps) {
  const map = useMap();
  useEffect(() => {
    if (latitude === null || longitude === null) return;
    map.flyTo([latitude, longitude], zoom, { duration: 0.6 });
  }, [map, latitude, longitude, zoom]);
  return null;
}

function sortBinsForMap(bins: Bin[]): Bin[] {
  return bins.slice().sort((a, b) => {
    const severity = SEVERITY_RANK[a.current_status] - SEVERITY_RANK[b.current_status];
    if (severity !== 0) return severity;
    return a.bin_id.localeCompare(b.bin_id);
  });
}

export function SmartMapPage() {
  const { refreshMs } = useSettings();
  const [searchParams, setSearchParams] = useSearchParams();
  const selectedId = searchParams.get('bin') ?? '';
  const routeParam = searchParams.get('route') ?? '';
  const routeId = /^\d+$/.test(routeParam) ? Number(routeParam) : null;

  const bins = useResource((signal) => listBins({}, signal), refreshMs);
  const route = useResource(
    (signal) => (routeId === null ? Promise.resolve(null) : getRoute(routeId, signal)),
    refreshMs,
    [routeId],
  );

  const items = useMemo(() => bins.data?.items ?? [], [bins.data]);
  const sortedBins = useMemo(() => sortBinsForMap(items), [items]);
  const selectedBin = useMemo(
    () => items.find((bin) => bin.bin_id === selectedId) ?? null,
    [items, selectedId],
  );
  const selectedRoute = route.data;
  const routePoints = useMemo(() => routeStopPoints(selectedRoute), [selectedRoute]);
  const routeCentre = useMemo(() => routeCenter(selectedRoute), [selectedRoute]);
  const routePolyline = useMemo(
    () => routePoints.map((point) => [point.latitude, point.longitude] as [number, number]),
    [routePoints],
  );

  const counts = useMemo(() => {
    const next: Record<string, number> = {};
    for (const bin of items) next[bin.current_status] = (next[bin.current_status] ?? 0) + 1;
    return next;
  }, [items]);

  const center: LatLngExpression = useMemo(() => {
    if (selectedBin) return [selectedBin.latitude, selectedBin.longitude];
    if (routeCentre) return routeCentre;
    if (items.length === 0) return FALLBACK_CENTER;
    const lat = items.reduce((sum, bin) => sum + bin.latitude, 0) / items.length;
    const lng = items.reduce((sum, bin) => sum + bin.longitude, 0) / items.length;
    return [lat, lng];
  }, [items, selectedBin, routeCentre]);

  const dataMode = useMemo(() => {
    if (!bins.data || bins.data.total === 0) return 'simulation';
    if (bins.data.hardware === 0) return 'simulation';
    if (bins.data.simulated === 0) return 'hardware';
    return 'mixed';
  }, [bins.data]);

  const selectBin = (binId: string | null) => {
    const next = new URLSearchParams(searchParams);
    if (binId) next.set('bin', binId);
    else next.delete('bin');
    setSearchParams(next, { replace: true });
  };

  const clearRoute = () => {
    const next = new URLSearchParams(searchParams);
    next.delete('route');
    setSearchParams(next, { replace: true });
  };

  const header = (
    <PageHeader
      eyebrow="Geospatial view"
      title="Smart City Map"
      subtitle="Every registered bin plotted on an OpenStreetMap base map. Marker colour follows the current bin status; select a bin to focus the map."
      actions={
        <>
          <button type="button" className="btn btn-secondary" onClick={bins.refresh}>
            <RefreshIcon spinning={bins.refreshing} />
            Refresh
          </button>
          <Link to="/bins" className="btn btn-primary">
            <ListIcon size={15} aria-hidden="true" />
            Bin list
          </Link>
        </>
      }
    />
  );

  if (bins.loading && !bins.data) {
    return (
      <>
        {header}
        <LoadingState label="Loading bin locations…" />
      </>
    );
  }

  if (bins.error && !bins.data) {
    return (
      <>
        {header}
        <ErrorState message={bins.error} onRetry={bins.refresh} />
      </>
    );
  }

  return (
    <>
      {header}

      <div className="page-stack">
        {bins.error && bins.data && (
          <Notice tone="warning">
            Refresh failed: {bins.error} Showing the last successfully loaded bin locations.
          </Notice>
        )}

        {bins.data && (
          <DataModeBanner
            mode={dataMode}
            simulatedBins={bins.data.simulated}
            hardwareBins={bins.data.hardware}
          />
        )}

        <Notice tone="info">
          <span className="notice-inline-icon">
            <Info size={14} aria-hidden="true" /> Map note:
          </span>{' '}
          Base map tiles are downloaded from OpenStreetMap and require internet access. Coordinate values are
          sample/demonstration locations from the bin registry. Markers show the latest stored state and refresh
          with HTTP polling. Route overlays connect stops with straight segments between bin coordinates (dashed)
          unless the route was planned with OSRM road distances.
        </Notice>

        {items.length === 0 ? (
          <div className="card">
            <div className="card-body">
              <EmptyState
                icon={MapIcon}
                title="No bins to show on the map"
                message="Register bins with latitude and longitude on the All Bins page, or run the simulator, to plot them here."
                action={
                  <Link to="/bins" className="btn btn-primary btn-sm">
                    Go to bin registry
                  </Link>
                }
              />
            </div>
          </div>
        ) : (
          <div className="map-layout">
            <section className="card map-card" aria-label="Bin location map">
              <div className="map-legend" aria-label="Map legend">
                {STATUS_ORDER.map((status) => (
                  <span key={status} className="map-legend-item">
                    <span
                      className="legend-dot"
                      style={{ backgroundColor: STATUS_COLORS[status] }}
                      aria-hidden="true"
                    />
                    {STATUS_META[status].label}
                    <strong>{counts[status] ?? 0}</strong>
                  </span>
                ))}
              </div>
              <div className="map-canvas-wrap">
                <MapContainer center={center} zoom={selectedBin ? 16 : 14} className="map-canvas" scrollWheelZoom>
                  <TileLayer url={TILE_URL} attribution={TILE_ATTRIBUTION} maxZoom={19} />
                  <MapFocus
                    latitude={selectedBin ? selectedBin.latitude : routeCentre ? routeCentre[0] : null}
                    longitude={selectedBin ? selectedBin.longitude : routeCentre ? routeCentre[1] : null}
                    zoom={selectedBin ? 16 : 14}
                  />
                  {routePolyline.length > 1 && (
                    <Polyline
                      positions={routePolyline}
                      pathOptions={{
                        color: '#2563eb',
                        weight: 4,
                        opacity: 0.85,
                        dashArray:
                          selectedRoute?.distance_method === 'osrm' ? undefined : '8 6',
                      }}
                    />
                  )}
                  {routePoints.map((point) => (
                    <CircleMarker
                      key={`route-stop-${point.sequence}`}
                      center={[point.latitude, point.longitude]}
                      radius={7}
                      pathOptions={{
                        color: '#ffffff',
                        weight: 2,
                        fillColor: '#2563eb',
                        fillOpacity: 0.95,
                      }}
                    >
                      <Tooltip direction="top" offset={[0, -6]} opacity={1}>
                        {point.sequence}. {point.binId}
                      </Tooltip>
                      <Popup>
                        <div className="map-popup">
                          <strong>
                            Stop {point.sequence}: {point.binId}
                          </strong>
                          <p className="map-popup-location">Route stop · {point.status}</p>
                          <Link
                            to={`/bins/${point.binId}`}
                            className="btn btn-primary btn-sm map-popup-link"
                          >
                            Open bin details
                          </Link>
                        </div>
                      </Popup>
                    </CircleMarker>
                  ))}
                  {sortedBins.map((bin) => {
                    const selected = bin.bin_id === selectedId;
                    return (
                      <CircleMarker
                        key={bin.bin_id}
                        center={[bin.latitude, bin.longitude]}
                        radius={selected ? 15 : 11}
                        pathOptions={{
                          color: selected ? '#0f172a' : '#ffffff',
                          weight: selected ? 3 : 2,
                          fillColor: STATUS_COLORS[bin.current_status],
                          fillOpacity: 0.92,
                        }}
                        eventHandlers={{
                          click: () => selectBin(bin.bin_id),
                        }}
                      >
                        <Tooltip direction="top" offset={[0, -8]} opacity={1}>
                          <span className="map-tooltip">
                            <strong>{bin.bin_id}</strong> · {STATUS_META[bin.current_status].label}
                            {bin.current_fill_percentage !== null
                              ? ` · ${formatPercent(bin.current_fill_percentage, 0)}`
                              : ''}
                          </span>
                        </Tooltip>
                        <Popup>
                          <div className="map-popup">
                            <div className="map-popup-head">
                              <strong>{bin.bin_id}</strong>
                              <StatusBadge status={bin.current_status} />
                            </div>
                            <p className="map-popup-location">{bin.location}</p>
                            <dl className="map-popup-facts">
                              <div>
                                <dt>Fill level</dt>
                                <dd>{formatPercent(bin.current_fill_percentage, 1)}</dd>
                              </div>
                              <div>
                                <dt>Sensor</dt>
                                <dd>{bin.current_sensor_status}</dd>
                              </div>
                              <div>
                                <dt>Last seen</dt>
                                <dd title={bin.last_seen_at ? formatDateTime(bin.last_seen_at) : 'Never'}>
                                  {bin.last_seen_at ? formatRelativeTime(bin.last_seen_at) : 'Never'}
                                </dd>
                              </div>
                              <div>
                                <dt>Source</dt>
                                <dd>{sourceLabel(bin.is_simulated)}</dd>
                              </div>
                            </dl>
                            <Link to={`/bins/${bin.bin_id}`} className="btn btn-primary btn-sm map-popup-link">
                              Open bin details
                            </Link>
                          </div>
                        </Popup>
                      </CircleMarker>
                    );
                  })}
                </MapContainer>
              </div>
              <div className="map-card-foot">
                <span>
                  <Layers size={14} aria-hidden="true" /> {pluralize(items.length, 'marker')} plotted ·{' '}
                  {selectedBin ? `Focused on ${selectedBin.bin_id}` : 'Showing all registered bins'}
                </span>
                {selectedBin && (
                  <button type="button" className="btn btn-ghost btn-sm" onClick={() => selectBin(null)}>
                    <Crosshair size={14} aria-hidden="true" />
                    Reset view
                  </button>
                )}
              </div>
            </section>

            <aside className="card map-side" aria-label="Bins on the map">
              {selectedRoute && (
                <div className="map-route-panel">
                  <div className="map-route-head">
                    <div>
                      <strong>{selectedRoute.route_code}</strong>
                      <span className="map-route-name">{selectedRoute.name}</span>
                    </div>
                    <button type="button" className="btn btn-ghost btn-sm" onClick={clearRoute}>
                      Clear
                    </button>
                  </div>
                  <div className="map-route-meta">
                    <span>{selectedRoute.status.replace('_', ' ')}</span>
                    <span>{selectedRoute.stop_count} stops</span>
                    <span>
                      {selectedRoute.total_distance_km === null
                        ? '—'
                        : `${selectedRoute.total_distance_km.toFixed(2)} km`}
                    </span>
                    <span>
                      {selectedRoute.distance_method === 'osrm'
                        ? 'OSRM road distances'
                        : 'Straight-line estimate'}
                    </span>
                  </div>
                  <Link to="/planning" className="btn btn-secondary btn-sm">
                    Open collection planning
                  </Link>
                </div>
              )}
              <div className="card-head">
                <div>
                  <h2>Bins on the map</h2>
                  <p className="card-subtitle">Sorted by urgency. Select a bin to pan the map to it.</p>
                </div>
                <MapPin size={20} className="card-head-icon" aria-hidden="true" />
              </div>
              <ul className="map-bin-list">
                {sortedBins.map((bin) => {
                  const selected = bin.bin_id === selectedId;
                  return (
                    <li key={bin.bin_id}>
                      <div className={`map-bin-row${selected ? ' map-bin-row-selected' : ''}`}>
                        <span
                          className="map-bin-swatch"
                          style={{ backgroundColor: STATUS_COLORS[bin.current_status] }}
                          aria-hidden="true"
                        />
                        <div className="map-bin-main">
                          <div className="map-bin-top">
                            <Link to={`/bins/${bin.bin_id}`} className="bin-id-link">
                              {bin.bin_id}
                            </Link>
                            <StatusBadge status={bin.current_status} />
                          </div>
                          <span className="map-bin-location">{bin.location}</span>
                          <span className="map-bin-meta">
                            {bin.current_fill_percentage !== null
                              ? `${formatPercent(bin.current_fill_percentage, 1)} full`
                              : 'No valid fill'}{' '}
                            · {sourceLabel(bin.is_simulated)}
                          </span>
                        </div>
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm map-focus-btn"
                          onClick={() => selectBin(bin.bin_id)}
                          aria-label={`Focus map on ${bin.bin_id}`}
                          title={`Focus map on ${bin.bin_id}`}
                        >
                          <Crosshair size={14} aria-hidden="true" />
                        </button>
                      </div>
                    </li>
                  );
                })}
              </ul>
              {bins.data && (
                <div className="map-side-foot">
                  <RefreshCw size={13} aria-hidden="true" />
                  {bins.lastUpdatedAt
                    ? `State loaded ${formatRelativeTime(bins.lastUpdatedAt.toISOString())}`
                    : 'Loading…'}
                </div>
              )}
            </aside>
          </div>
        )}
      </div>
    </>
  );
}
