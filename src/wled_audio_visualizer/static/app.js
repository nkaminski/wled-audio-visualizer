(() => {
  const SCOPE_LIMIT = 200;
  const PEAK_DECAY = 1.6;
  const el = (id) => document.getElementById(id);

  let paused = false;
  let autoScale = true;
  let lastArrivalMs = 0;
  let peakLampUntil = 0;
  let maxRaw = 0;
  let maxSmth = 0;
  let totalPeaks = 0;
  let dirty = false;

  const peakHold = new Array(16).fill(0);
  const labels = Array.from({ length: 16 }, (_, i) => `B${i}`);
  const scopeLabels = Array.from({ length: SCOPE_LIMIT }, () => "");
  const rawSeries = new Array(SCOPE_LIMIT).fill(null);
  const smthSeries = new Array(SCOPE_LIMIT).fill(null);
  const magSeries = new Array(SCOPE_LIMIT).fill(null);
  const peakSeries = new Array(SCOPE_LIMIT).fill(null);

  const binColor = (v) => (v >= 250 ? "#f43f5e" : v >= 200 ? "#f59e0b" : v >= 120 ? "#22c55e" : "#38bdf8");

  const fftChart = new Chart(el("fft-chart"), {
    type: "bar",
    data: {
      labels,
      datasets: [
        {
          label: "FFT Bin (0-255)",
          data: new Array(16).fill(0),
          backgroundColor: new Array(16).fill("#38bdf8"),
          borderRadius: 3,
          order: 2,
        },
        {
          type: "line",
          label: "Peak Hold",
          data: peakHold,
          borderColor: "#f8fafc",
          borderWidth: 0,
          pointStyle: "rect",
          pointRadius: 5,
          pointBackgroundColor: "#f8fafc",
          order: 1,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      normalized: true,
      scales: {
        x: { ticks: { color: "#94a3b8", font: { size: 10 } }, grid: { color: "#192439" } },
        y: { min: 0, max: 255, ticks: { color: "#94a3b8", stepSize: 64 }, grid: { color: "#192439" } },
      },
      plugins: { legend: { labels: { color: "#cbd5e1", boxWidth: 12 } } },
    },
  });

  const scopeChart = new Chart(el("scope-chart"), {
    type: "line",
    data: {
      labels: scopeLabels,
      datasets: [
        { label: "sampleRaw", data: rawSeries, borderColor: "#38bdf8", borderWidth: 1.6, pointRadius: 0, yAxisID: "y" },
        { label: "sampleSmth", data: smthSeries, borderColor: "#f59e0b", borderWidth: 2.2, pointRadius: 0, yAxisID: "y" },
        { label: "samplePeak", data: peakSeries, borderColor: "#f43f5e", backgroundColor: "#f43f5e", showLine: false, pointRadius: 4, yAxisID: "y" },
        { label: "FFT_Magnitude", data: magSeries, borderColor: "#a855f7", borderWidth: 1.3, pointRadius: 0, yAxisID: "yMag" },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      normalized: true,
      scales: {
        x: { display: false },
        y: { min: 0, ticks: { color: "#94a3b8" }, grid: { color: "#192439" } },
        yMag: { position: "right", min: 0, ticks: { color: "#c084fc" }, grid: { drawOnChartArea: false } },
      },
      plugins: { legend: { labels: { color: "#cbd5e1", boxWidth: 12 } } },
    },
  });

  function pushSeries(arr, value) {
    arr.shift();
    arr.push(value);
  }

  function ingestFrame(frame, stats) {
    if (paused || !frame) return;
    lastArrivalMs = performance.now();

    const bins = frame.fft_bins || [];
    const barData = fftChart.data.datasets[0].data;
    const barColors = fftChart.data.datasets[0].backgroundColor;
    for (let i = 0; i < 16; i++) {
      const val = bins[i] || 0;
      barData[i] = val;
      barColors[i] = binColor(val);
      peakHold[i] = Math.max(val, peakHold[i] - PEAK_DECAY);
    }

    maxRaw = Math.max(maxRaw, frame.sample_raw);
    maxSmth = Math.max(maxSmth, frame.sample_smooth);
    const isPeak = frame.sample_peak >= 1;
    if (isPeak) {
      totalPeaks += 1;
      peakLampUntil = lastArrivalMs + 180;
    }

    pushSeries(rawSeries, frame.sample_raw);
    pushSeries(smthSeries, frame.sample_smooth);
    pushSeries(magSeries, frame.fft_magnitude);
    pushSeries(peakSeries, isPeak ? Math.max(frame.sample_raw, frame.sample_smooth) : null);

    el("val-raw").textContent = frame.sample_raw.toFixed(1);
    el("val-raw-max").textContent = `max: ${maxRaw.toFixed(1)}`;
    el("val-smth").textContent = frame.sample_smooth.toFixed(1);
    el("val-smth-max").textContent = `max: ${maxSmth.toFixed(1)}`;
    el("val-peak-count").textContent = `${totalPeaks} peaks detected`;
    el("val-hz").textContent = `${frame.fft_major_peak_hz.toFixed(1)} Hz`;
    const binLabel = frame.dominant_bin >= 0 ? `Bin ${frame.dominant_bin}` : "—";
    el("val-note").textContent = `Note: ${frame.musical_note} | ${binLabel}`;
    el("val-mag").textContent = frame.fft_magnitude.toFixed(1);
    el("val-extra").textContent = `ZC: ${frame.zero_crossings} | Pressure: ${frame.pressure.toFixed(2)}`;

    if (stats) {
      el("meta-source").textContent = `${frame.sender_ip} · ${frame.protocol_version.toUpperCase()} (${frame.packet_size}B)`;
      el("meta-pps").textContent = `${stats.packets_per_second.toFixed(1)} Hz`;
      el("meta-drops").textContent = `${stats.dropped_frames} drops`;
    }
    const fc = frame.frame_counter === null ? "—" : `#${frame.frame_counter}`;
    el("pkt-meta").textContent = `Sender ${frame.sender_ip}:${frame.sender_port} | Frame ${fc}`;
    el("hex-dump").textContent = (frame.raw_hex || "").replace(/(.{2})/g, "$1 ").trim();
    dirty = true;
  }

  function renderTick() {
    const now = performance.now();
    const isFresh = lastArrivalMs > 0 && now - lastArrivalMs < 2000;
    el("status-pill").textContent = isFresh ? "LIVE UDP" : "WAITING FOR UDP";
    el("status-pill").className = isFresh ? "pill pill-live" : "pill pill-idle";

    const lit = now < peakLampUntil;
    el("val-peak").textContent = lit ? "PEAK!" : "IDLE";
    el("val-peak").classList.toggle("lit", lit);

    if (dirty) {
      fftChart.update("none");
      scopeChart.update("none");
      dirty = false;
    }
    requestAnimationFrame(renderTick);
  }

  el("btn-pause").addEventListener("click", () => {
    paused = !paused;
    el("btn-pause").textContent = paused ? "Resume" : "Pause";
    el("btn-pause").classList.toggle("btn-active", paused);
  });

  el("btn-scale").addEventListener("click", () => {
    autoScale = !autoScale;
    el("btn-scale").textContent = autoScale ? "Scale: Auto" : "Scale: 0-255";
    scopeChart.options.scales.y.max = autoScale ? undefined : 255;
    scopeChart.update("none");
  });

  el("btn-reset").addEventListener("click", async () => {
    peakHold.fill(0);
    rawSeries.fill(null);
    smthSeries.fill(null);
    magSeries.fill(null);
    peakSeries.fill(null);
    maxRaw = 0;
    maxSmth = 0;
    totalPeaks = 0;
    dirty = true;
    await fetch("/api/reset", { method: "POST" });
  });

  function connectWs() {
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(`${proto}//${location.host}/api/ws`);
    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        ingestFrame(msg.frame, msg.stats);
      } catch (_err) {
        return;
      }
    };
    ws.onclose = () => setTimeout(connectWs, 1000);
  }

  async function boot() {
    const resp = await fetch("/api/snapshot");
    if (resp.ok) {
      const snap = await resp.json();
      if (Array.isArray(snap.bins) && snap.bins.length === 16) {
        fftChart.data.labels = snap.bins.map((b) => `B${b.index} ${b.label.replace(" Hz", "")}`);
      }
      for (const frame of snap.history || []) {
        ingestFrame(frame, snap.stats || null);
      }
    }

    connectWs();
    requestAnimationFrame(renderTick);
  }

  boot();
})();
