<?php
/**
 * TRUST-MAIN DYNAMIC SIDEBAR & DISPATCH LOADER (EXPANDED ROLES)
 * Parses config/config.yaml directly for agencies, capabilities, and categories.
 * Supports: First Responders, Municipals, Municipal Contractors, Vendors, and TrustAdmins.
 */

if (session_status() === PHP_SESSION_NONE) {
    session_start();
}

// 1. Define Whitelist of Authorized Ecosystem Roles & Resolve Active Credential
$allowedRoles = [
    'trustadmin',
    'admin',
    'first_responder',
    'responder',
    'municipal',
    'municipals',
    'municipal_contractor',
    'contractor',
    'vendor'
];

$clientAdminRoles = [
    'municipal',
    'municipals',
    'municipal_contractor',
    'contractor'
];

$rawRole = strtolower($_GET['role'] ?? $_SESSION['role'] ?? 'first_responder');
$activeRole = in_array($rawRole, $allowedRoles, true) ? $rawRole : 'first_responder';
$_SESSION['role'] = $activeRole;

$isAdmin = in_array($activeRole, ['trustadmin', 'admin'], true);

// Strict Privilege Protection: Prevent unauthorized elevation to TrustAdmin
if (!$isAdmin && (strpos($rawRole, 'admin') !== false || (isset($_GET['role']) && strtolower($_GET['role']) === 'trustadmin'))) {
    $activeRole = 'first_responder';
    $_SESSION['role'] = 'first_responder';
}

$isClientAdmin = in_array($activeRole, $clientAdminRoles, true);
$municipalRepoUrl = 'https://github.com/PMR-Pubclications/Municipal-Resources';
$trustAdminAccountingUrl = 'accounting-dashboard.py?role=' . urlencode($activeRole);

// 2. Load Configuration from your exact config/config.yaml path
$configFile = __DIR__ . '/config/config.yaml';
$config = [];
if (file_exists($configFile) && function_exists('yaml_parse_file')) {
    $config = yaml_parse_file($configFile);
} else {
    $config = [
        'app_name' => 'Trust-Shell',
        'version' => '1.2',
        'agencies' => [],
        'capabilities' => [],
        'categories' => []
    ];
}

$appName = $config['app_name'] ?? 'Trust-Shell';
$appVersion = $config['version'] ?? '1.2';
$agencies = $config['agencies'] ?? [];
$capabilities = $config['capabilities'] ?? [];
$categories = $config['categories'] ?? [];

// 3. GitHub Directory Content Fetcher for dynamic asset links
function fetchGitHubFolderContents($folderPath) {
    $repoUser = 'PMR-Pubclications';
    $repoName = 'Trust-Main';
    $url = "https://api.github.com/repos/{$repoUser}/{$repoName}/contents/" . urlencode($folderPath);

    $ch = curl_init();
    curl_setopt($ch, CURLOPT_URL, $url);
    curl_setopt($ch, CURLOPT_RETURNTRANSFER, true);
    curl_setopt($ch, CURLOPT_USERAGENT, 'Trust-Shell-Sidebar');
    curl_setopt($ch, CURLOPT_TIMEOUT, 4);
    $response = curl_exec($ch);
    curl_close($ch);

    if (!$response) return [];
    $data = json_decode($response, true);
    return is_array($data) ? $data : [];
}

$phpAssets = fetchGitHubFolderContents('asset/php');
$legalAssets = fetchGitHubFolderContents('legal');
$pdfAssets = fetchGitHubFolderContents('asset/pdf');
$lastSyncTimestamp = date('Y-m-d\TH:i:s\Z');

// 4. Filter Capabilities based on Expanded Role Matrix & TrustAdmin Restrictions
$userCapabilities = array_filter($capabilities, function($item) use ($activeRole, $isAdmin) {
    if (!$isAdmin && ((isset($item['parent_title']) && $item['parent_title'] === 'TrustAdmin') || !empty($item['restricted']))) {
        return false;
    }
    if (empty($item['allowed_roles'])) return true;
    return in_array($activeRole, $item['allowed_roles'], true);
});

$currentPage = basename($_SERVER['PHP_SELF']);
?>

<!-- Sidebar Navigation (Trust-Main Environment) -->
<aside class="sidebar">
    <!-- Live System Clock & Lab ID -->
    <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.3rem;">
        <div id="os-live-clock" class="os-clock"></div>
        <span style="font-size: 0.7rem; color: var(--accent-color, #38bdf8); font-family: monospace;"><?= htmlspecialchars($config['system']['lab_id'] ?? 'LAB_01') ?></span>
    </div>

    <div class="brand">
        <span><?= htmlspecialchars($appName) ?></span>
        <span class="version-badge">v<?= htmlspecialchars($appVersion) ?></span>
    </div>

    <!-- Active Role Indicator Badge -->
    <div style="background: rgba(255,255,255,0.05); border: 1px solid rgba(255,255,255,0.1); border-radius: 4px; padding: 0.3rem 0.5rem; margin-bottom: 0.6rem; font-size: 0.72rem; font-family: monospace; color: var(--text-muted, #94a3b8);">
        ROLE: <strong style="color: var(--accent-color, #38bdf8);"><?= strtoupper(str_replace('_', ' ', $activeRole)) ?></strong>
    </div>

    <!-- Sync Timestamp & Blockchain Publisher Ledger Widget -->
    <div class="blockchain-status-badge">
        <div class="timestamp-label">&#9201; Sync: <?= htmlspecialchars($lastSyncTimestamp) ?></div>
        <a href="https://github.com/PMR-Pubclications/Trust-Main/blob/main/asset%2Fjava%2FballisticVideoAnalysis%2Fsrc%2FReportPackageService%26HTTP-Publisher.java"
           target="_blank" rel="noopener noreferrer" class="blockchain-link">
            &#9939; Blockchain Publisher Ledger &rarr;
        </a>
    </div>

    <!-- Role-Specific Accounting Access -->
    <?php if ($isAdmin || $isClientAdmin): ?>
    <div>
        <div class="nav-group-title">ACCOUNTING</div>
        <nav class="nav-links">
            <?php if ($isAdmin): ?>
                <a href="<?= htmlspecialchars($trustAdminAccountingUrl) ?>"
                   class="nav-link accounting-btn <?= ($currentPage === 'accounting-dashboard.py') ? 'active' : '' ?>">
                    &#128202; Accounting Dashboard
                </a>
            <?php elseif ($isClientAdmin): ?>
                <a href="<?= htmlspecialchars($municipalRepoUrl) ?>"
                   target="_blank" rel="noopener noreferrer"
                   class="nav-link accounting-btn">
                    &#127963; Municipal Resources Repository &rarr;
                </a>
            <?php endif; ?>
        </nav>
    </div>
    <?php endif; ?>

    <!-- Capabilities Section (Core Modules from config.yaml matched to Role) -->
    <div>
        <div class="nav-group-title">
            <?= $isAdmin ? 'TRUST ADMIN CONSOLE' : strtoupper(str_replace('_', ' ', $activeRole)) . ' MODULES' ?>
        </div>
        <nav class="nav-links">
            <?php foreach ($userCapabilities as $cap): ?>
                <?php $isActive = ($currentPage === $cap['url']); ?>
                <a href="<?= htmlspecialchars($cap['url']) ?>?role=<?= urlencode($activeRole) ?>"
                   class="nav-link <?= $isActive ? 'active' : '' ?>">
                    <?= $cap['icon'] ?> <?= htmlspecialchars($cap['title']) ?>
                </a>
            <?php endforeach; ?>

            <!-- Auto-Discovered PHP Assets (asset/php) -->
            <?php foreach ($phpAssets as $file): ?>
                <?php if (isset($file['type']) && $file['type'] === 'file'): ?>
                    <a href="<?= htmlspecialchars($file['html_url']) ?>" target="_blank" rel="noopener noreferrer" class="nav-link">
                        &#9881; <?= htmlspecialchars(pathinfo($file['name'], PATHINFO_FILENAME)) ?> &rarr;
                    </a>
                <?php endif; ?>
            <?php endforeach; ?>
        </nav>
    </div>

    <!-- Agencies Dispatch Section (Parsed directly from config.yaml agencies block) -->
    <?php if (!empty($agencies)): ?>
    <div>
        <div class="nav-group-title">AGENCY DISPATCH ENDPOINTS</div>
        <nav class="nav-links">
            <?php foreach ($agencies as $agencyKey => $agencyData): ?>
                <a href="<?= htmlspecialchars($agencyData['endpoint']) ?>" target="_blank" rel="noopener noreferrer" class="nav-link">
                    &#128225; <?= ucfirst($agencyKey) ?> <span style="font-size:0.65rem; color:var(--text-muted);">(<?= htmlspecialchars($agencyData['report_format']) ?>)</span>
                </a>
            <?php endforeach; ?>
        </nav>
    </div>
    <?php endif; ?>

    <!-- Legal & Regulatory (legal folder) -->
    <div>
        <div class="nav-group-title">LEGAL & REGULATORY</div>
        <nav class="nav-links">
            <?php if (!empty($legalAssets)): ?>
                <?php foreach ($legalAssets as $file): ?>
                    <?php if (isset($file['type']) && $file['type'] === 'file'): ?>
                        <a href="<?= htmlspecialchars($file['html_url']) ?>" target="_blank" rel="noopener noreferrer" class="nav-link">
                            &#9898; <?= htmlspecialchars(pathinfo($file['name'], PATHINFO_FILENAME)) ?> &rarr;
                        </a>
                    <?php endif; ?>
                <?php endforeach; ?>
            <?php else: ?>
                <a href="https://github.com/PMR-Pubclications/Trust-Main/blob/main/legal%2FAIinLawEnforcementCurrentFederalandStateLegalLandscape.html"
                   target="_blank" rel="noopener noreferrer" class="nav-link">
                    &#9898; AI in Law Enforcement Framework &rarr;
                </a>
            <?php endif; ?>
        </nav>
    </div>

    <!-- Restricted Category: TrustAdmin PDF Assets (asset/pdf) -->
    <?php if ($isAdmin && !empty($pdfAssets)): ?>
    <div>
        <div class="nav-group-title">TRUSTADMIN ASSETS (PDF)</div>
        <nav class="nav-links">
            <?php foreach ($pdfAssets as $file): ?>
                <?php if (isset($file['type']) && $file['type'] === 'file'): ?>
                    <a href="<?= htmlspecialchars($file['html_url']) ?>" target="_blank" rel="noopener noreferrer" class="nav-link">
                        &#128196; <?= htmlspecialchars(pathinfo($file['name'], PATHINFO_FILENAME)) ?> (PDF) &rarr;
                    </a>
                <?php endif; ?>
            <?php endforeach; ?>
        </nav>
    </div>
    <?php endif; ?>
</aside>

<style>
    .os-clock {
        font-family: var(--font-main, -apple-system, sans-serif);
        font-size: 0.85rem;
        font-weight: 600;
        color: var(--text-muted, #8a8d93);
        user-select: none;
    }
    .blockchain-status-badge {
        background: rgba(56, 189, 248, 0.08);
        border: 1px solid rgba(56, 189, 248, 0.25);
        border-radius: 4px;
        padding: 0.4rem 0.6rem;
        margin-bottom: 0.8rem;
        margin-top: 0.5rem;
    }
    .timestamp-label {
        font-size: 0.72rem;
        color: var(--text-muted, #94a3b8);
        font-family: monospace;
    }
    .blockchain-link {
        font-size: 0.75rem;
        color: var(--accent-color, #38bdf8);
        text-decoration: none;
        font-weight: bold;
        display: inline-block;
        margin-top: 0.2rem;
    }
    .blockchain-link:hover {
        text-decoration: underline;
    }
    .accounting-btn {
        font-weight: 600;
        border-left: 3px solid var(--accent-color, #38bdf8);
    }
</style>

<script>
    (function syncDeviceClock() {
        const clockEl = document.getElementById('os-live-clock');
        if (!clockEl) return;

        function tick() {
            const now = new Date();
            clockEl.textContent = now.toLocaleTimeString([], {
                hour: 'numeric',
                minute: '2-digit'
            });

            const millisUntilNextSecond = 1000 - now.getMilliseconds();
            setTimeout(tick, millisUntilNextSecond);
        }

        tick();
    })();
</script>
<?php
/**
 * Multi-Repository Ecosystem Scanner for Trust-Main
 * Dynamically scans all connected repositories for pages and enforces zero-trust filtering.
 */

class EcosystemScannerManager {
    private array $repositoryRegistry;
    private array $authorizedModules;
    private string $activeRole;

    public function __construct(array $repositoryRegistry, array $authorizedModules, string $activeRole = 'first_responder') {
        $this->repositoryRegistry = $repositoryRegistry;
        $this->authorizedModules = $authorizedModules;
        $this->activeRole = strtolower($activeRole);
    }

    private function isModuleAuthorizedForRole(string $repoKey, string $moduleId): bool {
        $isTrustAdmin = in_array($this->activeRole, ['trustadmin', 'admin'], true);
        $isClientAdmin = in_array($this->activeRole, ['municipal', 'municipals', 'municipal_contractor', 'contractor'], true);

        if ($moduleId === 'accounting-dashboard' || $moduleId === 'accounting_dashboard') {
            return $isTrustAdmin;
        }

        if ($repoKey === 'municipal_resources' && ($moduleId === 'accounting' || $moduleId === 'municipal_accounting')) {
            return $isClientAdmin || $isTrustAdmin;
        }

        return in_array($moduleId, $this->authorizedModules, true);
    }

    /**
     * Scans each repository directory on the filesystem and builds the authorized menu tree.
     */
    public function renderDynamicEcosystemMenu(): void {
        echo '<nav class="centralized-sidebar-nav" aria-label="Ecosystem Navigation">';
        echo '<ul class="nav-list">';

        foreach ($this->repositoryRegistry as $repoKey => $repoConfig) {
            $filesystemPath = rtrim($repoConfig['fs_path'], '/');
            $baseUrl = rtrim($repoConfig['base_url'], '/');

            if (!is_dir($filesystemPath)) {
                continue;
            }

            $files = scandir($filesystemPath);
            foreach ($files as $file) {
                if ($file === '.' || $file === '..') {
                    continue;
                }

                if (pathinfo($file, PATHINFO_EXTENSION) === 'php') {
                    $moduleId = pathinfo($file, PATHINFO_FILENAME);

                    if (!$this->isModuleAuthorizedForRole($repoKey, $moduleId)) {
                        continue;
                    }

                    $absoluteUrl = $baseUrl . '/' . $file;
                    $label = ucwords(str_replace(['_', '-'], ' ', $moduleId));

                    echo '<li class="nav-item repo-' . htmlspecialchars($repoKey, ENT_QUOTES, 'UTF-8') . '">';
                    echo '<a href="' . htmlspecialchars($absoluteUrl, ENT_QUOTES, 'UTF-8') . '" class="nav-link" target="_top">';
                    echo htmlspecialchars($label, ENT_QUOTES, 'UTF-8');
                    echo '</a>';
                    echo '</li>';
                }
            }
        }

        echo '</ul>';
        echo '</nav>';
    }
}

$activeAuthorizedModules = $sessionManifest['authorized_modules'] ?? [];

$ecosystemRepositories = [
    'trust_main' => [
        'fs_path' => '/var/www/trust-main/pages',
        'base_url' => 'https://trustmain.local/pages'
    ],
    'municipal_resources' => [
        'fs_path' => '/var/www/municipal-resources/static/php',
        'base_url' => 'https://municipal.local/static/php'
    ],
    'audio_video_engine' => [
        'fs_path' => '/var/www/audio-video-engine',
        'base_url' => 'https://av-engine.local'
    ],
    'annon_os' => [
        'fs_path' => '/var/www/annon-os/telemetry',
        'base_url' => 'https://annonos.local/telemetry'
    ],
    'trust_shell' => [
        'fs_path' => '/var/www/trust-shell/admin',
        'base_url' => 'https://shell.local/admin'
    ]
];

$scanner = new EcosystemScannerManager($ecosystemRepositories, $activeAuthorizedModules, $activeRole);
$scanner->renderDynamicEcosystemMenu();
?>
