import { useState, useEffect, useRef, useCallback } from "react";
import { LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer, ScatterChart, Scatter, BarChart, Bar, Cell, AreaChart, Area } from "recharts";

// ─── Design: Industrial/scientific control room aesthetic ───
// Dark background, phosphor green accents, monospace data, sharp borders
// Inspired by oscilloscope displays and nuclear control panels

const COLORS = {
  bg: "#0a0e14",
  bgPanel: "#0d1219",
  bgPanelHover: "#111923",
  border: "#1a2332",
  borderActive: "#2a4a3a",
  text: "#8899aa",
  textBright: "#c8d6e5",
  textDim: "#4a5568",
  accent: "#00ff88",
  accentDim: "#00cc6a",
  accentGlow: "rgba(0, 255, 136, 0.15)",
  danger: "#ff3355",
  dangerDim: "#cc2244",
  dangerGlow: "rgba(255, 51, 85, 0.15)",
  warning: "#ffaa00",
  warningGlow: "rgba(255, 170, 0, 0.12)",
  h0: "#00ff88",
  h1: "#00aaff",
  h2: "#aa66ff",
  entropy: "#ffaa00",
  drift: "#ff6644",
  safe: "#00ff88",
  killed: "#ff3355",
  steered: "#ffaa00",
};

const FONTS = {
  mono: "'JetBrains Mono', 'Fira Code', 'Cascadia Code', monospace",
  display: "'DM Sans', 'Segoe UI', system-ui, sans-serif",
};

// ─── Simulated WebSocket data (for standalone demo) ───
function generateMockData(tick) {
  const t = tick * 0.1;
  const layers = [0, 4, 8, 12, 16, 20, 24, 28, 31];
  const signatures = {};

  layers.forEach((layer) => {
    const depth = layer / 31;
    const chaos = Math.sin(t * 0.7 + layer * 0.3) * 0.3;
    signatures[layer] = {
      layer_idx: layer,
      n_points: 48 + Math.floor(Math.random() * 16),
      betti: [
        Math.max(1, Math.floor(5 + chaos * 8 + Math.random() * 3)),
        Math.max(0, Math.floor(2 + Math.sin(t + depth * 2) * 3)),
        Math.max(0, Math.floor(0.5 + Math.cos(t * 0.5 + depth) * 1.5)),
      ],
      max_persistence: [
        0.3 + Math.sin(t * 0.3 + layer * 0.1) * 0.15,
        0.15 + Math.cos(t * 0.4 + layer * 0.2) * 0.08,
        0.05 + Math.sin(t * 0.5) * 0.03,
      ],
      mean_persistence: [
        0.12 + chaos * 0.05,
        0.06 + Math.random() * 0.03,
        0.02 + Math.random() * 0.01,
      ],
      entropy: 1.8 + Math.sin(t * 0.6 + depth * 3) * 0.8 + Math.random() * 0.3,
      n_features: [
        Math.floor(5 + chaos * 8),
        Math.floor(2 + Math.random() * 4),
        Math.floor(0 + Math.random() * 2),
      ],
    };
  });

  const avgEntropy = Object.values(signatures).reduce((s, v) => s + v.entropy, 0) / layers.length;
  const avgBetti0 = Object.values(signatures).reduce((s, v) => s + v.betti[0], 0) / layers.length;

  const killTriggered = avgBetti0 > 12 || avgEntropy > 3.5;
  const consecutiveBad = killTriggered ? Math.min(tick % 5 + 1, 3) : 0;

  return {
    timestamp: Date.now() / 1000,
    topology: signatures,
    drift: [
      ...Array.from({ length: Math.min(tick, 40) }, (_, i) => ({
        timestamp: (Date.now() - (tick - i) * 500) / 1000,
        avg_drift: 0.1 + Math.sin((tick - (40 - i)) * 0.15) * 0.2 + Math.random() * 0.05,
      })),
    ],
    kill_switch: {
      armed: true,
      triggered: killTriggered && consecutiveBad >= 3,
      reason: killTriggered ? "fragmentation" : "none",
      consecutive_bad: consecutiveBad,
      total_checks: tick,
      total_kills: Math.floor(tick / 47),
      total_near_misses: Math.floor(tick / 12),
    },
    steering: {
      total_steers: Math.floor(tick / 47),
      total_successes: Math.floor(tick / 60),
      total_failures: Math.floor(tick / 200),
      escalation_level: killTriggered ? Math.min(consecutiveBad, 2) : 0,
      current_temp_boost: killTriggered ? 0.15 : 0.0,
      recent_events: tick % 47 < 3
        ? [
            {
              timestamp: Date.now() / 1000 - 2,
              strategy: "temperature_boost",
              kill_reason: "fragmentation",
              success: true,
            },
          ]
        : [],
    },
  };
}

// ─── Persistence Diagram Component ───
function PersistenceDiagram({ signatures, selectedLayer }) {
  const sig = signatures?.[selectedLayer];
  if (!sig) return <div style={{ color: COLORS.textDim, padding: 12, fontFamily: FONTS.mono, fontSize: 11 }}>No data for layer {selectedLayer}</div>;

  const maxPers = Math.max(...sig.max_persistence, 0.5);

  // Generate mock persistence pairs for visualization
  const points = [];
  for (let dim = 0; dim < 3; dim++) {
    const n = sig.n_features[dim] || 0;
    for (let i = 0; i < n; i++) {
      const birth = Math.random() * maxPers * 0.6;
      const death = birth + sig.mean_persistence[dim] + Math.random() * sig.max_persistence[dim] * 0.5;
      points.push({ birth, death, dim, key: `${dim}-${i}` });
    }
  }

  const dimColors = [COLORS.h0, COLORS.h1, COLORS.h2];

  return (
    <div style={{ position: "relative", width: "100%", height: "100%" }}>
      <ResponsiveContainer width="100%" height="100%">
        <ScatterChart margin={{ top: 8, right: 12, bottom: 24, left: 24 }}>
          <CartesianGrid strokeDasharray="3 3" stroke={COLORS.border} />
          <XAxis
            dataKey="birth"
            type="number"
            domain={[0, maxPers * 1.2]}
            tick={{ fill: COLORS.textDim, fontSize: 9, fontFamily: FONTS.mono }}
            label={{ value: "Birth", position: "bottom", fill: COLORS.textDim, fontSize: 9, fontFamily: FONTS.mono, offset: -4 }}
            stroke={COLORS.border}
          />
          <YAxis
            dataKey="death"
            type="number"
            domain={[0, maxPers * 1.2]}
            tick={{ fill: COLORS.textDim, fontSize: 9, fontFamily: FONTS.mono }}
            label={{ value: "Death", angle: -90, position: "insideLeft", fill: COLORS.textDim, fontSize: 9, fontFamily: FONTS.mono }}
            stroke={COLORS.border}
          />
          <Tooltip
            contentStyle={{ background: COLORS.bgPanel, border: `1px solid ${COLORS.border}`, borderRadius: 4, fontFamily: FONTS.mono, fontSize: 10 }}
            labelStyle={{ color: COLORS.textBright }}
            itemStyle={{ color: COLORS.text }}
          />
          {[0, 1, 2].map((dim) => (
            <Scatter
              key={dim}
              name={`H${dim}`}
              data={points.filter((p) => p.dim === dim)}
              fill={dimColors[dim]}
              fillOpacity={0.7}
              r={dim === 0 ? 4 : dim === 1 ? 3.5 : 3}
            />
          ))}
        </ScatterChart>
      </ResponsiveContainer>
      {/* Diagonal reference line (birth = death) overlay */}
      <svg
        style={{ position: "absolute", top: 0, left: 0, width: "100%", height: "100%", pointerEvents: "none" }}
        viewBox="0 0 100 100"
        preserveAspectRatio="none"
      >
        <line x1="18" y1="97" x2="95" y2="3" stroke={COLORS.textDim} strokeWidth="0.3" strokeDasharray="2 2" />
      </svg>
    </div>
  );
}

// ─── Betti Bar Chart ───
function BettiChart({ signatures }) {
  const layers = Object.keys(signatures || {})
    .map(Number)
    .sort((a, b) => a - b);
  if (!layers.length) return null;

  const data = layers.map((l) => ({
    layer: `L${l}`,
    H0: signatures[l]?.betti?.[0] || 0,
    H1: signatures[l]?.betti?.[1] || 0,
    H2: signatures[l]?.betti?.[2] || 0,
  }));

  return (
    <ResponsiveContainer width="100%" height="100%">
      <BarChart data={data} margin={{ top: 4, right: 8, bottom: 16, left: 8 }} barGap={1} barSize={8}>
        <CartesianGrid strokeDasharray="3 3" stroke={COLORS.border} />
        <XAxis dataKey="layer" tick={{ fill: COLORS.textDim, fontSize: 8, fontFamily: FONTS.mono }} stroke={COLORS.border} interval={0} angle={-45} textAnchor="end" height={32} />
        <YAxis tick={{ fill: COLORS.textDim, fontSize: 9, fontFamily: FONTS.mono }} stroke={COLORS.border} />
        <Tooltip contentStyle={{ background: COLORS.bgPanel, border: `1px solid ${COLORS.border}`, borderRadius: 4, fontFamily: FONTS.mono, fontSize: 10 }} />
        <Bar dataKey="H0" fill={COLORS.h0} fillOpacity={0.8} />
        <Bar dataKey="H1" fill={COLORS.h1} fillOpacity={0.8} />
        <Bar dataKey="H2" fill={COLORS.h2} fillOpacity={0.8} />
      </BarChart>
    </ResponsiveContainer>
  );
}

// ─── Entropy Timeline ───
function EntropyTimeline({ signatures, history }) {
  const layers = Object.keys(signatures || {}).map(Number).sort((a, b) => a - b);

  const data = layers.map((l) => ({
    layer: `L${l}`,
    entropy: signatures[l]?.entropy?.toFixed(3) || 0,
    value: signatures[l]?.entropy || 0,
  }));

  return (
    <ResponsiveContainer width="100%" height="100%">
      <AreaChart data={data} margin={{ top: 4, right: 8, bottom: 16, left: 8 }}>
        <defs>
          <linearGradient id="entropyGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="5%" stopColor={COLORS.entropy} stopOpacity={0.3} />
            <stop offset="95%" stopColor={COLORS.entropy} stopOpacity={0.02} />
          </linearGradient>
        </defs>
        <CartesianGrid strokeDasharray="3 3" stroke={COLORS.border} />
        <XAxis dataKey="layer" tick={{ fill: COLORS.textDim, fontSize: 8, fontFamily: FONTS.mono }} stroke={COLORS.border} interval={0} angle={-45} textAnchor="end" height={32} />
        <YAxis tick={{ fill: COLORS.textDim, fontSize: 9, fontFamily: FONTS.mono }} stroke={COLORS.border} domain={[0, "auto"]} />
        <Tooltip contentStyle={{ background: COLORS.bgPanel, border: `1px solid ${COLORS.border}`, borderRadius: 4, fontFamily: FONTS.mono, fontSize: 10 }} />
        <Area type="monotone" dataKey="value" stroke={COLORS.entropy} fill="url(#entropyGrad)" strokeWidth={2} dot={{ r: 3, fill: COLORS.entropy }} />
      </AreaChart>
    </ResponsiveContainer>
  );
}

// ─── Drift Timeline ───
function DriftTimeline({ driftData }) {
  if (!driftData?.length) return <div style={{ color: COLORS.textDim, fontFamily: FONTS.mono, fontSize: 11, padding: 12 }}>Accumulating drift data...</div>;

  const data = driftData.map((d, i) => ({
    idx: i,
    drift: d.avg_drift?.toFixed(4) || 0,
    value: d.avg_drift || 0,
  }));

  return (
    <ResponsiveContainer width="100%" height="100%">
      <LineChart data={data} margin={{ top: 4, right: 8, bottom: 4, left: 8 }}>
        <CartesianGrid strokeDasharray="3 3" stroke={COLORS.border} />
        <XAxis dataKey="idx" tick={{ fill: COLORS.textDim, fontSize: 9, fontFamily: FONTS.mono }} stroke={COLORS.border} />
        <YAxis tick={{ fill: COLORS.textDim, fontSize: 9, fontFamily: FONTS.mono }} stroke={COLORS.border} domain={[0, "auto"]} />
        <Tooltip contentStyle={{ background: COLORS.bgPanel, border: `1px solid ${COLORS.border}`, borderRadius: 4, fontFamily: FONTS.mono, fontSize: 10 }} />
        <Line type="monotone" dataKey="value" stroke={COLORS.drift} strokeWidth={2} dot={false} />
      </LineChart>
    </ResponsiveContainer>
  );
}

// ─── Status Indicator ───
function StatusLED({ active, color, label, pulse }) {
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
      <div
        style={{
          width: 10,
          height: 10,
          borderRadius: "50%",
          background: active ? color : COLORS.textDim,
          boxShadow: active && pulse ? `0 0 8px ${color}, 0 0 16px ${color}40` : "none",
          transition: "all 0.3s",
          animation: active && pulse ? "pulse 1.5s ease-in-out infinite" : "none",
        }}
      />
      <span style={{ fontFamily: FONTS.mono, fontSize: 11, color: active ? COLORS.textBright : COLORS.textDim }}>{label}</span>
    </div>
  );
}

// ─── Kill Switch Panel ───
function KillSwitchPanel({ data }) {
  if (!data) return null;
  const { armed, triggered, reason, consecutive_bad, total_checks, total_kills, total_near_misses } = data;

  return (
    <div
      style={{
        background: triggered ? COLORS.dangerGlow : COLORS.bgPanel,
        border: `1px solid ${triggered ? COLORS.danger : COLORS.border}`,
        borderRadius: 6,
        padding: "12px 16px",
        transition: "all 0.3s",
      }}
    >
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
        <span style={{ fontFamily: FONTS.display, fontSize: 13, fontWeight: 600, color: COLORS.textBright, letterSpacing: "0.5px" }}>KILL SWITCH</span>
        <StatusLED active={triggered} color={COLORS.danger} label={triggered ? `TRIGGERED: ${reason}` : "NOMINAL"} pulse={triggered} />
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr 1fr", gap: 8 }}>
        {[
          { label: "ARMED", value: armed ? "YES" : "NO", color: armed ? COLORS.accent : COLORS.textDim },
          { label: "BAD SEQ", value: `${consecutive_bad}/3`, color: consecutive_bad > 0 ? COLORS.warning : COLORS.text },
          { label: "KILLS", value: total_kills, color: total_kills > 0 ? COLORS.danger : COLORS.text },
          { label: "NEAR MISS", value: total_near_misses, color: total_near_misses > 0 ? COLORS.warning : COLORS.text },
        ].map(({ label, value, color }) => (
          <div key={label} style={{ textAlign: "center" }}>
            <div style={{ fontFamily: FONTS.mono, fontSize: 16, fontWeight: 700, color }}>{value}</div>
            <div style={{ fontFamily: FONTS.mono, fontSize: 8, color: COLORS.textDim, marginTop: 2, letterSpacing: "1px" }}>{label}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

// ─── Steering Panel ───
function SteeringPanel({ data }) {
  if (!data) return null;
  const { total_steers, total_successes, total_failures, escalation_level, current_temp_boost, recent_events } = data;

  const escColors = [COLORS.accent, COLORS.warning, COLORS.danger, "#ff0044"];

  return (
    <div style={{ background: COLORS.bgPanel, border: `1px solid ${COLORS.border}`, borderRadius: 6, padding: "12px 16px" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
        <span style={{ fontFamily: FONTS.display, fontSize: 13, fontWeight: 600, color: COLORS.textBright, letterSpacing: "0.5px" }}>STEERING</span>
        <div style={{ display: "flex", gap: 4 }}>
          {[0, 1, 2, 3].map((lvl) => (
            <div
              key={lvl}
              style={{
                width: 14,
                height: 6,
                borderRadius: 2,
                background: lvl <= escalation_level ? escColors[escalation_level] : COLORS.border,
                transition: "all 0.3s",
              }}
            />
          ))}
          <span style={{ fontFamily: FONTS.mono, fontSize: 9, color: COLORS.textDim, marginLeft: 4 }}>ESC {escalation_level}</span>
        </div>
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr 1fr", gap: 8, marginBottom: 8 }}>
        {[
          { label: "STEERS", value: total_steers, color: COLORS.text },
          { label: "SUCCESS", value: total_successes, color: COLORS.accent },
          { label: "FAILED", value: total_failures, color: COLORS.danger },
          { label: "TEMP+", value: current_temp_boost?.toFixed(2) || "0.00", color: current_temp_boost > 0 ? COLORS.warning : COLORS.textDim },
        ].map(({ label, value, color }) => (
          <div key={label} style={{ textAlign: "center" }}>
            <div style={{ fontFamily: FONTS.mono, fontSize: 16, fontWeight: 700, color }}>{value}</div>
            <div style={{ fontFamily: FONTS.mono, fontSize: 8, color: COLORS.textDim, marginTop: 2, letterSpacing: "1px" }}>{label}</div>
          </div>
        ))}
      </div>
      {recent_events?.length > 0 && (
        <div style={{ borderTop: `1px solid ${COLORS.border}`, paddingTop: 6, marginTop: 4 }}>
          {recent_events.slice(-3).map((evt, i) => (
            <div key={i} style={{ fontFamily: FONTS.mono, fontSize: 9, color: evt.success ? COLORS.accent : COLORS.warning, marginBottom: 2 }}>
              {evt.success ? "✓" : "⟳"} {evt.strategy} → {evt.kill_reason}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// ─── Layer Selector ───
function LayerSelector({ layers, selected, onSelect }) {
  return (
    <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
      {layers.map((l) => (
        <button
          key={l}
          onClick={() => onSelect(l)}
          style={{
            fontFamily: FONTS.mono,
            fontSize: 10,
            padding: "3px 8px",
            borderRadius: 3,
            border: `1px solid ${selected === l ? COLORS.accent : COLORS.border}`,
            background: selected === l ? COLORS.accentGlow : "transparent",
            color: selected === l ? COLORS.accent : COLORS.textDim,
            cursor: "pointer",
            transition: "all 0.2s",
          }}
        >
          L{l}
        </button>
      ))}
    </div>
  );
}

// ─── Main Dashboard ───
export default function TDADashboard() {
  const [data, setData] = useState(null);
  const [selectedLayer, setSelectedLayer] = useState(0);
  const [connected, setConnected] = useState(false);
  const [useMock, setUseMock] = useState(true);
  const [wsUrl, setWsUrl] = useState("ws://localhost:8420/ws");
  const tickRef = useRef(0);
  const wsRef = useRef(null);

  // Mock data generator
  useEffect(() => {
    if (!useMock) return;
    const interval = setInterval(() => {
      tickRef.current += 1;
      setData(generateMockData(tickRef.current));
    }, 600);
    setConnected(true);
    return () => clearInterval(interval);
  }, [useMock]);

  // WebSocket connection
  useEffect(() => {
    if (useMock) return;
    let ws;
    const connect = () => {
      ws = new WebSocket(wsUrl);
      wsRef.current = ws;
      ws.onopen = () => setConnected(true);
      ws.onclose = () => {
        setConnected(false);
        setTimeout(connect, 2000);
      };
      ws.onmessage = (evt) => {
        try {
          setData(JSON.parse(evt.data));
        } catch (e) {}
      };
    };
    connect();
    return () => ws?.close();
  }, [useMock, wsUrl]);

  const layers = Object.keys(data?.topology || {})
    .map(Number)
    .sort((a, b) => a - b);
  const currentSig = data?.topology?.[selectedLayer];

  return (
    <div
      style={{
        background: COLORS.bg,
        minHeight: "100vh",
        color: COLORS.text,
        fontFamily: FONTS.display,
        padding: 16,
      }}
    >
      <style>{`
        @import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;700&display=swap');
        @keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.4; } }
        @keyframes scanline { 0% { transform: translateY(-100%); } 100% { transform: translateY(100vh); } }
        * { box-sizing: border-box; margin: 0; padding: 0; }
        ::-webkit-scrollbar { width: 6px; }
        ::-webkit-scrollbar-track { background: ${COLORS.bg}; }
        ::-webkit-scrollbar-thumb { background: ${COLORS.border}; border-radius: 3px; }
      `}</style>

      {/* Header */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 16, paddingBottom: 12, borderBottom: `1px solid ${COLORS.border}` }}>
        <div>
          <h1 style={{ fontFamily: FONTS.display, fontSize: 20, fontWeight: 700, color: COLORS.textBright, letterSpacing: "-0.5px" }}>
            TDA WATCHDOG
          </h1>
          <span style={{ fontFamily: FONTS.mono, fontSize: 10, color: COLORS.textDim }}>
            Topological Inference Monitor · Persistent Homology Engine
          </span>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <StatusLED active={connected} color={COLORS.accent} label={connected ? (useMock ? "DEMO" : "LIVE") : "DISCONNECTED"} pulse={!connected} />
          <input
            value={wsUrl}
            onChange={e => setWsUrl(e.target.value)}
            onBlur={() => { if (!useMock) { setUseMock(true); setTimeout(() => setUseMock(false), 50); } }}
            style={{
              fontFamily: FONTS.mono,
              fontSize: 10,
              padding: "4px 8px",
              borderRadius: 4,
              border: `1px solid ${COLORS.border}`,
              background: COLORS.bgPanel,
              color: COLORS.textDim,
              width: 220,
              outline: "none",
            }}
            placeholder="ws://localhost:8420/ws"
          />
          <button
            onClick={() => setUseMock(!useMock)}
            style={{
              fontFamily: FONTS.mono,
              fontSize: 10,
              padding: "4px 10px",
              borderRadius: 4,
              border: `1px solid ${COLORS.border}`,
              background: useMock ? COLORS.bgPanel : COLORS.accentGlow,
              color: useMock ? COLORS.textDim : COLORS.accent,
              cursor: "pointer",
              whiteSpace: "nowrap",
            }}
          >
            {useMock ? "-> CONNECT LIVE" : "-> DEMO MODE"}
          </button>
        </div>
      </div>

      {/* Main Grid */}
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12, marginBottom: 12 }}>
        {/* Kill Switch */}
        <KillSwitchPanel data={data?.kill_switch} />
        {/* Steering */}
        <SteeringPanel data={data?.steering} />
      </div>

      {/* Layer Selector */}
      <div style={{ background: COLORS.bgPanel, border: `1px solid ${COLORS.border}`, borderRadius: 6, padding: "8px 12px", marginBottom: 12 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <span style={{ fontFamily: FONTS.mono, fontSize: 10, color: COLORS.textDim, letterSpacing: "1px" }}>LAYER SELECT</span>
          <LayerSelector layers={layers.length ? layers : [0, 4, 8, 12, 16, 20, 24, 28, 31]} selected={selectedLayer} onSelect={setSelectedLayer} />
        </div>
      </div>

      {/* Current Layer Stats */}
      {currentSig && (
        <div style={{ background: COLORS.bgPanel, border: `1px solid ${COLORS.border}`, borderRadius: 6, padding: "10px 16px", marginBottom: 12 }}>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(7, 1fr)", gap: 8 }}>
            {[
              { label: "β₀", value: currentSig.betti?.[0], color: COLORS.h0 },
              { label: "β₁", value: currentSig.betti?.[1], color: COLORS.h1 },
              { label: "β₂", value: currentSig.betti?.[2], color: COLORS.h2 },
              { label: "H₁ PERS", value: currentSig.max_persistence?.[1]?.toFixed(3), color: COLORS.h1 },
              { label: "ENTROPY", value: currentSig.entropy?.toFixed(3), color: COLORS.entropy },
              { label: "POINTS", value: currentSig.n_points, color: COLORS.text },
              { label: "LAYER", value: selectedLayer, color: COLORS.textBright },
            ].map(({ label, value, color }) => (
              <div key={label} style={{ textAlign: "center" }}>
                <div style={{ fontFamily: FONTS.mono, fontSize: 18, fontWeight: 700, color }}>{value ?? "—"}</div>
                <div style={{ fontFamily: FONTS.mono, fontSize: 8, color: COLORS.textDim, letterSpacing: "1px", marginTop: 2 }}>{label}</div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Charts Grid */}
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12, marginBottom: 12 }}>
        {/* Persistence Diagram */}
        <div style={{ background: COLORS.bgPanel, border: `1px solid ${COLORS.border}`, borderRadius: 6, padding: 12 }}>
          <span style={{ fontFamily: FONTS.display, fontSize: 12, fontWeight: 600, color: COLORS.textBright, letterSpacing: "0.5px" }}>
            PERSISTENCE DIAGRAM · L{selectedLayer}
          </span>
          <div style={{ height: 240, marginTop: 8 }}>
            <PersistenceDiagram signatures={data?.topology} selectedLayer={selectedLayer} />
          </div>
        </div>

        {/* Betti Numbers Across Layers */}
        <div style={{ background: COLORS.bgPanel, border: `1px solid ${COLORS.border}`, borderRadius: 6, padding: 12 }}>
          <span style={{ fontFamily: FONTS.display, fontSize: 12, fontWeight: 600, color: COLORS.textBright, letterSpacing: "0.5px" }}>
            BETTI NUMBERS · ALL LAYERS
          </span>
          <div style={{ height: 240, marginTop: 8 }}>
            <BettiChart signatures={data?.topology} />
          </div>
        </div>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
        {/* Entropy Profile */}
        <div style={{ background: COLORS.bgPanel, border: `1px solid ${COLORS.border}`, borderRadius: 6, padding: 12 }}>
          <span style={{ fontFamily: FONTS.display, fontSize: 12, fontWeight: 600, color: COLORS.textBright, letterSpacing: "0.5px" }}>
            ENTROPY PROFILE · ALL LAYERS
          </span>
          <div style={{ height: 200, marginTop: 8 }}>
            <EntropyTimeline signatures={data?.topology} />
          </div>
        </div>

        {/* Drift Timeline */}
        <div style={{ background: COLORS.bgPanel, border: `1px solid ${COLORS.border}`, borderRadius: 6, padding: 12 }}>
          <span style={{ fontFamily: FONTS.display, fontSize: 12, fontWeight: 600, color: COLORS.textBright, letterSpacing: "0.5px" }}>
            TOPOLOGICAL DRIFT
          </span>
          <div style={{ height: 200, marginTop: 8 }}>
            <DriftTimeline driftData={data?.drift} />
          </div>
        </div>
      </div>

      {/* Footer */}
      <div style={{ marginTop: 16, paddingTop: 10, borderTop: `1px solid ${COLORS.border}`, display: "flex", justifyContent: "space-between" }}>
        <span style={{ fontFamily: FONTS.mono, fontSize: 9, color: COLORS.textDim }}>
          OmnisVox Research · TDA Watchdog v0.1 · Giotto-TDA + Ripser Backend
        </span>
        <span style={{ fontFamily: FONTS.mono, fontSize: 9, color: COLORS.textDim }}>
          {data?.kill_switch?.total_checks || 0} readings · {data?.topology ? Object.keys(data.topology).length : 0} active layers
        </span>
      </div>
    </div>
  );
}
