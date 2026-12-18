import { BarChart3, CalendarRange, ChartColumn, Clock, Info, LineChart as LineChartIcon, TrendingUp } from 'lucide-react';
import { useMemo, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { Link } from 'react-router-dom';
import type { Prediction } from '../api/types';
import { getFillTrends, getPredictions, listBins } from '../api/endpoints';
import { DataModeBanner } from '../components/DataModeBadge';
import { FillBar } from '../components/FillBar';
import { PageHeader } from '../components/PageHeader';
import { PredictionStateBadge } from '../components/PredictionStateBadge';
import {
  EmptyState,
  ErrorState,
  LoadingState,
  Notice,
  RefreshIcon,
} from '../components/StateViews';
import { StatusBadge } from '../components/StatusBadge';
import { secondaryPollMs, useSettings } from '../context/SettingsContext';
import { useResource } from '../hooks/useResource';
import {
  CHART_PALETTE,
  CONFIDENCE_LABELS,
  formatDateTime,
  formatDayLabel,
  formatDuration,
  formatNumber,
  formatPercent,
  formatRate,
  formatShortDate,
  humanizeReason,
  pluralize,
} from '../utils/format';
import {
  buildDailyTrendPoints,
  buildWastePoints,
  pivotBinSeries,
} from '../utils/telemetry';

const DAY_OPTIONS = [7, 14, 30, 90];
const WINDOW_OPTIONS = [6, 12, 24, 48, 72];

const TOOLTIP_STYLE = {
  borderRadius: 10,
  border: '1px solid #e2e8f0',
  fontSize: 12,
  boxShadow: '0 8px 24px rgba(15, 23, 42, 0.12)',
} as const;

function sortPredictions(predictions: Prediction[]): Prediction[] {
  return predictions.slice().sort((a, b) => {
    if (a.is_prediction !== b.is_prediction) return a.is_prediction ? -1 : 1;
    if (a.is_prediction && b.is_prediction) {
      return (a.estimated_hours_to_full ?? Number.MAX_VALUE) - (b.estimated_hours_to_full ?? Number.MAX_VALUE);
    }
    return a.bin_id.localeCompare(b.bin_id);
  });
}

export function AnalyticsPage() {
  const { refreshMs } = useSettings();
  const [days, setDays] = useState(7);
  const [binId, setBinId] = useState('');
  const [windowHours, setWindowHours] = useState(24);

  const bins = useResource((signal) => listBins({}, signal), secondaryPollMs(refreshMs, 15000));
  const trends = useResource(
    (signal) => getFillTrends({ days, bin_id: binId || undefined }, signal),
    refreshMs,
    [days, binId],
  );
  const predictions = useResource(
    (signal) => getPredictions({ window_hours: windowHours, bin_id: binId || undefined }, signal),
    refreshMs,
    [windowHours, binId],
  );

  const refreshAll = () => {
    bins.refresh();
    trends.refresh();
    predictions.refresh();
  };

  const dailyPoints = useMemo(() => (trends.data ? buildDailyTrendPoints(trends.data) : []), [trends.data]);
  const wastePoints = useMemo(() => (trends.data ? buildWastePoints(trends.data) : []), [trends.data]);
  const { rows: binSeriesRows, binIds } = useMemo(
    () => (trends.data ? pivotBinSeries(trends.data.bin_series) : { rows: [], binIds: [] }),
    [trends.data],
  );
  const sortedPredictions = useMemo(
    () => (predictions.data ? sortPredictions(predictions.data.predictions) : []),
    [predictions.data],
  );

  const dataMode = useMemo(() => {
    if (!bins.data || bins.data.total === 0) return 'simulation';
    if (bins.data.hardware === 0) return 'simulation';
    if (bins.data.simulated === 0) return 'hardware';
    return 'mixed';
  }, [bins.data]);

  const selectedBin = bins.data?.items.find((bin) => bin.bin_id === binId) ?? null;

  const header = (
    <PageHeader
      eyebrow="Insights"
      title="Analytics & predictions"
      subtitle="Daily fill trends, estimated waste generation and statistical time-to-full forecasts from stored readings."
      actions={
        <button type="button" className="btn btn-secondary" onClick={refreshAll}>
          <RefreshIcon spinning={trends.refreshing || predictions.refreshing} />
          Refresh
        </button>
      }
    />
  );

  return (
    <>
      {header}

      <div className="page-stack">
        {bins.data && (
          <DataModeBanner
            mode={dataMode}
            simulatedBins={bins.data.simulated}
            hardwareBins={bins.data.hardware}
          />
        )}

        <section className="card control-card" aria-label="Analytics controls">
          <div className="control-bar">
            <label className="field field-inline">
              <span className="field-label">
                <CalendarRange size={14} aria-hidden="true" /> Trend period
              </span>
              <select
                className="input"
                value={days}
                onChange={(event) => setDays(Number(event.target.value))}
              >
                {DAY_OPTIONS.map((option) => (
                  <option key={option} value={option}>
                    Last {option} days
                  </option>
                ))}
              </select>
            </label>

            <label className="field field-inline">
              <span className="field-label">
                <ChartColumn size={14} aria-hidden="true" /> Bin
              </span>
              <select
                className="input"
                value={binId}
                onChange={(event) => setBinId(event.target.value)}
              >
                <option value="">All active bins</option>
                {bins.data?.items.map((bin) => (
                  <option key={bin.bin_id} value={bin.bin_id}>
                    {bin.bin_id} — {bin.location}
                  </option>
                ))}
              </select>
            </label>

            <label className="field field-inline">
              <span className="field-label">
                <Clock size={14} aria-hidden="true" /> Prediction lookback
              </span>
              <select
                className="input"
                value={windowHours}
                onChange={(event) => setWindowHours(Number(event.target.value))}
              >
                {WINDOW_OPTIONS.map((option) => (
                  <option key={option} value={option}>
                    Last {option} hours
                  </option>
                ))}
              </select>
            </label>
          </div>
          <p className="control-hint">
            {selectedBin
              ? `Showing ${selectedBin.bin_id} (${selectedBin.location}).`
              : 'Showing all active bins. Trends use valid sensor readings only; sensor-error events are excluded.'}
          </p>
        </section>

        {trends.error && trends.data && (
          <Notice tone="warning">
            Trend refresh failed: {trends.error} Showing the last successfully loaded data.
          </Notice>
        )}

        {trends.loading && !trends.data ? (
          <LoadingState label="Loading analytics…" />
        ) : trends.error && !trends.data ? (
          <ErrorState message={trends.error} onRetry={refreshAll} />
        ) : trends.data ? (
          <>
            <div className="grid-2">
              <section className="card" aria-labelledby="daily-trend-heading">
                <div className="card-head">
                  <div>
                    <h2 id="daily-trend-heading">Daily fill trend</h2>
                    <p className="card-subtitle">
                      Average, minimum and maximum fill per day over the last {pluralize(days, 'day')}.
                    </p>
                  </div>
                  <LineChartIcon size={20} className="card-head-icon" aria-hidden="true" />
                </div>
                <div className="card-body">
                  {dailyPoints.length === 0 ? (
                    <EmptyState
                      compact
                      icon={LineChartIcon}
                      title="No trend data in this period"
                      message="No valid readings were stored for the selected bin and period. Try a longer period or run the history generator/simulator."
                    />
                  ) : (
                    <div className="chart-box chart-box-lg">
                      <ResponsiveContainer width="100%" height="100%">
                        <LineChart data={dailyPoints} margin={{ top: 10, right: 16, bottom: 4, left: -8 }}>
                          <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
                          <XAxis
                            dataKey="date"
                            tickFormatter={formatDayLabel}
                            tick={{ fontSize: 11, fill: '#64748b' }}
                            tickLine={false}
                            minTickGap={16}
                          />
                          <YAxis
                            domain={[0, 100]}
                            ticks={[0, 25, 50, 75, 100]}
                            tick={{ fontSize: 11, fill: '#64748b' }}
                            tickFormatter={(value: number) => `${value}%`}
                            width={46}
                            tickLine={false}
                            axisLine={false}
                          />
                          <Tooltip
                            contentStyle={TOOLTIP_STYLE}
                            labelFormatter={(label) => formatShortDate(`${String(label)}T12:00:00Z`)}
                            formatter={(value, name) => [`${Number(value).toFixed(1)}%`, String(name)]}
                          />
                          <Legend wrapperStyle={{ fontSize: 12 }} />
                          <Line
                            type="monotone"
                            dataKey="maximum"
                            name="Max"
                            stroke="#dc2626"
                            strokeWidth={1.5}
                            strokeDasharray="4 4"
                            dot={false}
                            isAnimationActive={false}
                          />
                          <Line
                            type="monotone"
                            dataKey="average"
                            name="Average"
                            stroke="#0f766e"
                            strokeWidth={2.5}
                            dot={{ r: 2.5, fill: '#0f766e', strokeWidth: 0 }}
                            activeDot={{ r: 5 }}
                            isAnimationActive={false}
                          />
                          <Line
                            type="monotone"
                            dataKey="minimum"
                            name="Min"
                            stroke="#2563eb"
                            strokeWidth={1.5}
                            strokeDasharray="4 4"
                            dot={false}
                            isAnimationActive={false}
                          />
                        </LineChart>
                      </ResponsiveContainer>
                    </div>
                  )}
                </div>
              </section>

              <section className="card" aria-labelledby="waste-heading">
                <div className="card-head">
                  <div>
                    <h2 id="waste-heading">Estimated waste generation</h2>
                    <p className="card-subtitle">
                      Daily fill increases in percentage points (pp) — an estimate from fill changes, not weight.
                    </p>
                  </div>
                  <BarChart3 size={20} className="card-head-icon" aria-hidden="true" />
                </div>
                <div className="card-body">
                  {wastePoints.length === 0 ? (
                    <EmptyState
                      compact
                      icon={BarChart3}
                      title="No waste-generation estimate available"
                      message="This chart needs positive day-over-day fill increases within the selected period."
                    />
                  ) : (
                    <div className="chart-box chart-box-lg">
                      <ResponsiveContainer width="100%" height="100%">
                        <BarChart data={wastePoints} margin={{ top: 10, right: 16, bottom: 4, left: -8 }}>
                          <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
                          <XAxis
                            dataKey="date"
                            tickFormatter={formatDayLabel}
                            tick={{ fontSize: 11, fill: '#64748b' }}
                            tickLine={false}
                            minTickGap={12}
                          />
                          <YAxis
                            tick={{ fontSize: 11, fill: '#64748b' }}
                            width={46}
                            tickLine={false}
                            axisLine={false}
                            tickFormatter={(value: number) => `${value}`}
                          />
                          <Tooltip
                            contentStyle={TOOLTIP_STYLE}
                            labelFormatter={(label) => formatShortDate(`${String(label)}T12:00:00Z`)}
                            formatter={(value) => [`${Number(value).toFixed(1)} pp`, 'Estimated increase']}
                          />
                          <Bar
                            dataKey="estimated"
                            name="Estimated waste generated (pp)"
                            fill="#0f766e"
                            radius={[4, 4, 0, 0]}
                            maxBarSize={38}
                            isAnimationActive={false}
                          />
                        </BarChart>
                      </ResponsiveContainer>
                    </div>
                  )}
                  <p className="footnote">
                    Estimated as the sum of positive day-over-day increases in average fill percentage per day,
                    capped at 100 pp. It indicates relative filling activity, not collected weight or volume.
                  </p>
                </div>
              </section>
            </div>

            <section className="card" aria-labelledby="bin-compare-heading">
              <div className="card-head">
                <div>
                  <h2 id="bin-compare-heading">Per-bin daily fill series</h2>
                  <p className="card-subtitle">Average fill percentage per day for each bin in the period.</p>
                </div>
                <TrendingUp size={20} className="card-head-icon" aria-hidden="true" />
              </div>
              <div className="card-body">
                {binIds.length === 0 || binSeriesRows.length === 0 ? (
                  <EmptyState
                    compact
                    icon={TrendingUp}
                    title="No per-bin series available"
                    message="Valid readings are needed to build per-bin daily series for this period."
                  />
                ) : (
                  <div className="chart-box chart-box-lg">
                    <ResponsiveContainer width="100%" height="100%">
                      <LineChart data={binSeriesRows} margin={{ top: 10, right: 16, bottom: 4, left: -8 }}>
                        <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
                        <XAxis
                          dataKey="date"
                          tickFormatter={formatDayLabel}
                          tick={{ fontSize: 11, fill: '#64748b' }}
                          tickLine={false}
                          minTickGap={16}
                        />
                        <YAxis
                          domain={[0, 100]}
                          ticks={[0, 25, 50, 75, 100]}
                          tick={{ fontSize: 11, fill: '#64748b' }}
                          tickFormatter={(value: number) => `${value}%`}
                          width={46}
                          tickLine={false}
                          axisLine={false}
                        />
                        <Tooltip
                          contentStyle={TOOLTIP_STYLE}
                          labelFormatter={(label) => formatShortDate(`${String(label)}T12:00:00Z`)}
                          formatter={(value, name) => [`${Number(value).toFixed(1)}%`, String(name)]}
                        />
                        <Legend wrapperStyle={{ fontSize: 12 }} />
                        {binIds.map((id, index) => (
                          <Line
                            key={id}
                            type="monotone"
                            dataKey={id}
                            name={id}
                            stroke={CHART_PALETTE[index % CHART_PALETTE.length]}
                            strokeWidth={2}
                            dot={{ r: 2, strokeWidth: 0, fill: CHART_PALETTE[index % CHART_PALETTE.length] }}
                            activeDot={{ r: 4 }}
                            connectNulls={false}
                            isAnimationActive={false}
                          />
                        ))}
                      </LineChart>
                    </ResponsiveContainer>
                  </div>
                )}
              </div>
            </section>

            <section className="card" aria-labelledby="comparison-heading">
              <div className="card-head">
                <div>
                  <h2 id="comparison-heading">Bin comparison</h2>
                  <p className="card-subtitle">
                    Summary of valid readings per bin over the last {pluralize(days, 'day')}.
                  </p>
                </div>
              </div>
              <div className="card-body">
                {trends.data.bin_comparison.length === 0 ? (
                  <EmptyState compact icon={ChartColumn} title="No bins to compare" />
                ) : (
                  <div className="table-wrap table-wrap-inner">
                    <table className="data-table compact-table">
                      <caption className="sr-only">Fill statistics by bin</caption>
                      <thead>
                        <tr>
                          <th scope="col">Bin</th>
                          <th scope="col">Status</th>
                          <th scope="col">Average fill</th>
                          <th scope="col">Latest fill</th>
                          <th scope="col">Max fill</th>
                          <th scope="col" className="align-right">Valid readings</th>
                        </tr>
                      </thead>
                      <tbody>
                        {trends.data.bin_comparison.map((row) => (
                          <tr key={row.bin_id}>
                            <td>
                              <Link to={`/bins/${row.bin_id}`} className="bin-id-link">
                                {row.bin_id}
                              </Link>
                              <span className="cell-sub">{row.location}</span>
                            </td>
                            <td>
                              <StatusBadge status={row.current_status} />
                            </td>
                            <td className="fill-cell">
                              {row.average_fill_percentage !== null ? (
                                <FillBar
                                  value={row.average_fill_percentage}
                                  status={row.current_status}
                                  size="sm"
                                  label={`${row.bin_id} average fill`}
                                />
                              ) : (
                                <span className="muted">No valid readings</span>
                              )}
                            </td>
                            <td>{formatPercent(row.latest_fill_percentage, 1)}</td>
                            <td>{formatPercent(row.max_fill_percentage, 1)}</td>
                            <td className="align-right">{formatNumber(row.reading_count)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </section>
          </>
        ) : null}

        <section aria-labelledby="predictions-heading" className="section-block">
          <div className="section-head">
            <div>
              <h2 id="predictions-heading">Time-to-full predictions</h2>
              <p className="section-subtitle">
                {predictions.data
                  ? `${pluralize(predictions.data.predictions.length, 'bin')} evaluated over a ${predictions.data.window_hours}-hour lookback · generated ${formatDateTime(predictions.data.generated_at)}`
                  : 'Statistical forecasts from recent valid fill readings.'}
              </p>
            </div>
            {predictions.data && (
              <button type="button" className="btn btn-secondary btn-sm" onClick={predictions.refresh}>
                <RefreshIcon spinning={predictions.refreshing} />
                Recalculate
              </button>
            )}
          </div>

          <Notice tone="info">
            <span className="notice-inline-icon">
              <Info size={14} aria-hidden="true" /> Prediction disclaimer:
            </span>{' '}
            These are statistical estimates, not machine learning and not guarantees.{' '}
            {predictions.data?.methodology ??
              'Estimated time-to-full = remaining capacity ÷ fill rate, where the fill rate is the robust linear-regression slope of valid fill readings after the latest collection-style drop, with MAD-based outlier removal.'}
          </Notice>

          {predictions.error && predictions.data && (
            <Notice tone="warning">
              Prediction refresh failed: {predictions.error} Showing the last successfully loaded estimates.
            </Notice>
          )}

          {predictions.loading && !predictions.data ? (
            <LoadingState label="Calculating predictions…" />
          ) : predictions.error && !predictions.data ? (
            <ErrorState message={predictions.error} onRetry={predictions.refresh} />
          ) : sortedPredictions.length === 0 ? (
            <div className="card">
              <div className="card-body">
                <EmptyState
                  icon={Clock}
                  title="No predictions to show"
                  message="Register bins and collect valid readings first. Estimates need at least 3 valid readings spanning 15 minutes with a positive fill trend."
                />
              </div>
            </div>
          ) : (
            <div className="prediction-card-grid">
              {sortedPredictions.map((prediction) => (
                <article key={prediction.bin_id} className="card prediction-card">
                  <div className="prediction-card-head">
                    <div>
                      <Link to={`/bins/${prediction.bin_id}`} className="bin-id-link">
                        {prediction.bin_id}
                      </Link>
                      <p className="prediction-location">{prediction.location}</p>
                    </div>
                    <PredictionStateBadge state={prediction.state} reason={prediction.reason} />
                  </div>

                  <div className="prediction-card-hero">
                    {prediction.is_prediction ? (
                      <>
                        <div className="prediction-hero-value">
                          {formatDuration(prediction.estimated_hours_to_full)}
                        </div>
                        <p className="prediction-hero-sub">
                          Estimated time to full
                          {prediction.estimated_full_at
                            ? ` · around ${formatDateTime(prediction.estimated_full_at)}`
                            : ''}
                        </p>
                      </>
                    ) : (
                      <p className="prediction-card-reason">{humanizeReason(prediction.reason)}</p>
                    )}
                  </div>

                  <dl className="prediction-facts">
                    <div>
                      <dt>Current fill</dt>
                      <dd>{formatPercent(prediction.current_fill_percentage, 1)}</dd>
                    </div>
                    <div>
                      <dt>Fill rate</dt>
                      <dd>{formatRate(prediction.fill_rate_pp_per_hour)}</dd>
                    </div>
                    <div>
                      <dt>Remaining capacity</dt>
                      <dd>{formatPercent(prediction.remaining_capacity_percentage, 1)}</dd>
                    </div>
                    <div>
                      <dt>Confidence</dt>
                      <dd>{CONFIDENCE_LABELS[prediction.confidence] ?? prediction.confidence}</dd>
                    </div>
                    <div>
                      <dt>Readings used</dt>
                      <dd>{formatNumber(prediction.readings_used)}</dd>
                    </div>
                    <div>
                      <dt>Lookback</dt>
                      <dd>{predictions.data?.window_hours ?? windowHours} h</dd>
                    </div>
                  </dl>
                  {prediction.is_prediction && (
                    <p className="prediction-card-foot">
                      Prediction only — confirm with the next sensor readings before scheduling collection.
                    </p>
                  )}
                </article>
              ))}
            </div>
          )}
        </section>
      </div>
    </>
  );
}
