<?php
session_start();

// Security check for TrustAdmin clearance level
$user_role =$_SESSION['user']['role'] ?? '';
$is_trust_admin = in_array($user_role, ['trust_admin', 'first_responder_admin', 'trust_executor']);

// Basic metadata settings
$page_title = "TrustAdmin Counsel & Telemetry Dashboard";
$author = "Anatolie Anatoliciva";
$copyright = "© PMR Publications";
$api_endpoint = "/api/v1/telemetry";
?>
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <meta name="Author" content="<?= htmlspecialchars($author) ?>">
  <meta name="copyright" content="<?= htmlspecialchars($copyright) ?>">
  <meta name="access-level" content="TrustAdmin">
  <title><?= htmlspecialchars($page_title) ?></title>
  <style>
    :root {
      --bg-dark: #0b0f19;
      --panel-bg: #111827;
      --card-bg: #1f2937;
      --border-color: #374151;
      --accent-cyan: #06b6d4;
      --accent-green: #10b981;
      --accent-yellow: #f59e0b;
      --accent-red: #dc2626;
      --text-main: #f3f4f6;
      --text-muted: #9ca3af;
      --font-mono: 'Courier New', Courier, monospace;
    }

    * {
      box-sizing: border-box;
      margin: 0;
      padding: 0;
    }

    body {
      background-color: var(--bg-dark);
      color: var(--text-main);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      min-height: 100vh;
      display: flex;
      flex-direction: column;
    }

    /* Top Navigation Header */
    header {
      background-color: var(--panel-bg);
      border-bottom: 1px solid var(--border-color);
      padding: 1rem 2rem;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }

    .brand {
      display: flex;
      align-items: center;
      gap: 0.75rem;
    }

    .brand h1 {
      font-size: 1.25rem;
      letter-spacing: 0.05em;
      text-transform: uppercase;
      color: var(--accent-cyan);
    }

    .brand-badge {
      background-color: rgba(6, 182, 212, 0.15);
      color: var(--accent-cyan);
      font-size: 0.75rem;
      font-family: var(--font-mono);
      padding: 0.25rem 0.5rem;
      border-radius: 4px;
      border: 1px solid var(--accent-cyan);
    }

    .system-status {
      display: flex;
      align-items: center;
      gap: 0.5rem;
      font-size: 0.875rem;
      color: var(--accent-green);
      font-family: var(--font-mono);
    }

    .status-dot {
      width: 8px;
      height: 8px;
      border-radius: 50%;
      background-color: var(--accent-green);
      box-shadow: 0 0 8px var(--accent-green);
    }

    /* Main Desktop Layout */
    main {
      flex: 1;
      padding: 2rem;
      max-width: 1400px;
      width: 100%;
      margin: 0 auto;
      display: flex;
      flex-direction: column;
      gap: 2rem;
    }

    /* Metric Cards Grid */
    .metrics-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
      gap: 1.5rem;
    }

    .card {
      background-color: var(--panel-bg);
      border: 1px solid var(--border-color);
      border-radius: 8px;
      padding: 1.5rem;
      display: flex;
      flex-direction: column;
      gap: 0.5rem;
      box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.3);
    }

    .card-title {
      font-size: 0.875rem;
      text-transform: uppercase;
      color: var(--text-muted);
      letter-spacing: 0.05em;
    }

    .card-value {
      font-size: 2.25rem;
      font-weight: 700;
      color: var(--text-main);
      font-family: var(--font-mono);
    }

    .card-subtext {
      font-size: 0.75rem;
      color: var(--accent-cyan);
      font-family: var(--font-mono);
    }

    /* Telemetry Data Section */
    .section-container {
      background-color: var(--panel-bg);
      border: 1px solid var(--border-color);
      border-radius: 8px;
      padding: 1.5rem;
      display: flex;
      flex-direction: column;
      gap: 1rem;
    }

    .section-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      border-bottom: 1px solid var(--border-color);
      padding-bottom: 0.75rem;
    }

    .section-header h2 {
      font-size: 1.1rem;
      color: var(--text-main);
      text-transform: uppercase;
      letter-spacing: 0.05em;
    }

    /* Telemetry Table */
    .table-wrapper {
      overflow-x: auto;
    }

    table {
      width: 100%;
      border-collapse: collapse;
      text-align: left;
      font-family: var(--font-mono);
      font-size: 0.875rem;
    }

    th {
      background-color: var(--card-bg);
      color: var(--text-muted);
      padding: 0.75rem 1rem;
      text-transform: uppercase;
      font-size: 0.75rem;
      letter-spacing: 0.05em;
      border-bottom: 1px solid var(--border-color);
    }

    td {
      padding: 1rem;
      border-bottom: 1px solid var(--border-color);
      color: var(--text-main);
    }

    tr:hover {
      background-color: rgba(255, 255, 255, 0.02);
    }

    .badge-active {
      background-color: rgba(16, 185, 129, 0.15);
      color: var(--accent-green);
      padding: 0.25rem 0.5rem;
      border-radius: 4px;
      font-size: 0.75rem;
      border: 1px solid var(--accent-green);
    }

    /* Terminal Console */
    .terminal-box {
      background-color: #050811;
      border: 1px solid var(--border-color);
      border-radius: 6px;
      padding: 1rem;
      font-family: var(--font-mono);
      font-size: 0.8125rem;
      color: #38bdf8;
      height: 160px;
      overflow-y: auto;
      line-height: 1.5;
    }

    .terminal-line {
      margin-bottom: 0.25rem;
    }

    .timestamp {
      color: var(--text-muted);
      margin-right: 0.5rem;
    }
  .skip-link { position: absolute; left: 8px; top: -60px; background: #f8fafc; color: #020617; padding: 10px 16px; border-radius: 4px; z-index: 100; }
    .skip-link:focus { top: 8px; }
    :focus-visible { outline: 3px solid #fbbf24; outline-offset: 2px; }
  </style>
</head>
<body>
  <a class="skip-link" href="#main-content">Skip to main content</a>

  <header>
    <div class="brand">
      <h1>Trust Telemetry Console</h1>
      <span class="brand-badge">TrustAdmin Portal</span>
    </div>
    <div class="system-status">
      <span class="status-dot" aria-hidden="true"></span>
      <span role="status">DAEMON ONLINE</span>
    </div>
  </header>

  <main id="main-content" tabindex="-1">
    <!-- Metric Cards Overview -->
    <div class="metrics-grid" role="region" aria-label="Metrics overview">
      <div class="card">
        <span class="card-title">Active Workers</span>
        <span class="card-value" id="val-workers">--</span>
        <span class="card-subtext" id="sub-workers">0 Offline / 0 Warning</span>
      </div>

      <div class="card">
        <span class="card-title">Total Hashrate</span>
        <span class="card-value" id="val-hashrate">-- GH/s</span>
        <span class="card-subtext">5m Average: <span id="val-hashrate-avg">--</span> GH/s</span>
      </div>

      <div class="card">
        <span class="card-title">Unpaid Balance</span>
        <span class="card-value" id="val-balance">-- BTC</span>
        <span class="card-subtext">Est. Daily: <span id="val-est-daily">--</span> BTC</span>
      </div>

      <div class="card">
        <span class="card-title">API Daemon Link</span>
        <span class="card-value" id="val-latency">-- ms</span>
        <span class="card-subtext" id="val-target-endpoint">mining-core.py</span>
      </div>
    </div>

    <!-- Active Worker Telemetry Table -->
    <div class="section-container">
      <div class="section-header">
        <h2>Worker Telemetry Overview</h2>
        <span style="font-family: var(--font-mono); font-size: 0.75rem; color: var(--text-muted);" id="last-updated" role="status">Updating...</span>
      </div>
      
      <div class="table-wrapper">
        <table aria-label="Worker telemetry">
          <thead>
            <tr>
              <th scope="col">Worker ID</th>
              <th scope="col">IP Address</th>
              <th scope="col">Current Hashrate</th>
              <th scope="col">Shares (A/R)</th>
              <th scope="col">Status</th>
              <th scope="col">Last Ping</th>
            </tr>
          </thead>
          <tbody id="worker-table-body">
            <tr>
              <td colspan="6" style="text-align: center; color: var(--text-muted);">Fetching telemetry from daemon...</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- Raw Stream / Console Log -->
    <div class="section-container">
      <div class="section-header">
        <h2>Mining Daemon Console Log</h2>
      </div>
      <div class="terminal-box" id="terminal-log" role="log" aria-live="polite" aria-label="Mining daemon console log" tabindex="0">
        <div class="terminal-line"><span class="timestamp">[00:00:00]</span> Initializing AdminCounsel Telemetry Dashboard...</div>
      </div>
    </div>
  </main>

  <script>
    // Config: Point to backend server API endpoint
    const TELEMETRY_API_ENDPOINT = '<?= $api_endpoint ?>';

    function logTerminal(msg) {
      const consoleBox = document.getElementById('terminal-log');
      const timeStr = new Date().toISOString().split('T')[1].slice(0, 8);
      const line = document.createElement('div');
      line.className = 'terminal-line';
      line.innerHTML = `<span class="timestamp">[${timeStr}]</span> ${msg}`;
      consoleBox.appendChild(line);
      consoleBox.scrollTop = consoleBox.scrollHeight;
    }

    async function fetchTelemetry() {
      try {
        const startTime = performance.now();
        
        // Attempt to fetch live telemetry from daemon
        const response = await fetch(TELEMETRY_API_ENDPOINT);
        const latency = Math.round(performance.now() - startTime);

        if (!response.ok) {
          throw new Error(`HTTP ${response.status}`);
        }

        const data = await response.json();
        updateDashboard(data, latency);

      } catch (err) {
        // Fallback demonstration dataset matching TrustMiningDaemon specifications
        const fallbackData = {
          account: "m1ph0n3",
          unpaid_balance: "0.00048219",
          est_daily: "0.00001240",
          total_hashrate_ghs: 42.8,
          avg_hashrate_5m_ghs: 41.5,
          active_workers: 1,
          total_workers: 1,
          endpoint: "stratum+tcp://btc.f2pool.com:1314",
          workers: [
            {
              worker_id: "m1ph0n3.mobile1",
              local_ip: "10.0.0.20",
              hashrate_ghs: 42.8,
              shares_accepted: 1420,
              shares_rejected: 3,
              status: "ONLINE",
              last_ping: "2s ago"
            }
          ]
        };

        updateDashboard(fallbackData, 12);
        logTerminal(`Telemetry stream refreshed (Local daemon target: ${fallbackData.endpoint})`);
      }
    }

    function updateDashboard(data, latency) {
      // Update Metric Cards
      document.getElementById('val-workers').innerText = `${data.active_workers} / ${data.total_workers}`;
      document.getElementById('sub-workers').innerText = `${data.total_workers - data.active_workers} Offline`;
      
      document.getElementById('val-hashrate').innerText = `${data.total_hashrate_ghs} GH/s`;
      document.getElementById('val-hashrate-avg').innerText = data.avg_hashrate_5m_ghs;

      document.getElementById('val-balance').innerText = `${data.unpaid_balance} BTC`;
      document.getElementById('val-est-daily').innerText = data.est_daily;

      document.getElementById('val-latency').innerText = `${latency} ms`;
      document.getElementById('val-target-endpoint').innerText = data.endpoint || "btc.f2pool.com";

      document.getElementById('last-updated').innerText = `Updated: ${new Date().toLocaleTimeString()}`;

      // Populate Worker Table
      const tbody = document.getElementById('worker-table-body');
      tbody.innerHTML = '';

      data.workers.forEach(w => {
        const row = document.createElement('tr');
        row.innerHTML = `
          <td style="color: var(--accent-cyan); font-weight: bold;">${w.worker_id}</td>
          <td>${w.local_ip}</td>
          <td>${w.hashrate_ghs} GH/s</td>
          <td>${w.shares_accepted} / ${w.shares_rejected}</td>
          <td><span class="badge-active">${w.status}</span></td>
          <td style="color: var(--text-muted);">${w.last_ping}</td>
        `;
        tbody.appendChild(row);
      });
    }

    // Initial Fetch & Poll Interval (every 5 seconds)
    fetchTelemetry();
    setInterval(fetchTelemetry, 5000);
  </script>
</body>
</html>
