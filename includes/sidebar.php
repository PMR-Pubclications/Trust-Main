<?php
if (session_status() === PHP_SESSION_NONE) {
    session_start();
}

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

$rawRole = strtolower(trim((string) ($_GET['role'] ?? $_SESSION['role'] ?? 'first_responder')));
$activeRole = in_array($rawRole, $allowedRoles, true) ? $rawRole : 'first_responder';

// Strict Privilege Check: Only exact 'trustadmin' or 'admin' qualifies
$isTrustAdmin = in_array($activeRole, ['trustadmin', 'admin'], true);

if (!$isTrustAdmin && (strpos($rawRole, 'admin') !== false || (isset($_GET['role']) && strtolower((string) $_GET['role']) === 'trustadmin'))) {
    $activeRole = 'first_responder';
    $isTrustAdmin = false;
}

$_SESSION['role'] = $activeRole;
$isClientAdmin = !$isTrustAdmin && in_array($activeRole, $clientAdminRoles, true);

$configFile = __DIR__ . '/../config/config.yaml';
if (!file_exists($configFile) && file_exists(__DIR__ . '/config/config.yaml')) {
    $configFile = __DIR__ . '/config/config.yaml';
}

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

function fetchGitHubFolderContents(string $folderPath): array {
    $repoUser = 'PMR-Pubclications';
    $repoName = 'Trust-Main';
    $url = "https://api.github.com/repos/{$repoUser}/{$repoName}/contents/" . str_replace('%2F', '/', rawurlencode($folderPath));

    $ch = curl_init();
    curl_setopt($ch, CURLOPT_URL, $url);
    curl_setopt($ch, CURLOPT_RETURNTRANSFER, true);
    curl_setopt($ch, CURLOPT_USERAGENT, 'Trust-Shell-Sidebar');
    curl_setopt($ch, CURLOPT_TIMEOUT, 4);
    $response = curl_exec($ch);
    curl_close($ch);

    if (!$response) {
        return [];
    }
    $data = json_decode($response, true);
    return is_array($data) ? $data : [];
}

// Only fetch accounting folder contents when session is verified Trust-Admin
$accountingAssets = $isTrustAdmin ? fetchGitHubFolderContents('asset/php/accounting') : [];
$legalAssets = fetchGitHubFolderContents('legal');
$pdfAssets = $isTrustAdmin ? fetchGitHubFolderContents('asset/pdf') : [];
$lastSyncTimestamp = date('Y-m-d\TH:i:s\Z');

$trustAdminDashboardUrl = '/asset/php/accounting/accounting-dashboard.php?role=' . urlencode($activeRole);
$municipalRepoUrl = 'https://github.com/PMR-Pubclications/Municipal-Resources';

$userCapabilities = array_filter($capabilities, function ($item) use ($activeRole, $isTrustAdmin) {
    $url = strtolower((string) ($item['url'] ?? ''));
    $title = strtolower((string) ($item['title'] ?? ''));

    // Strip any accounting capability items for non-TrustAdmin roles
    if (!$isTrustAdmin && (strpos($url, 'accounting') !== false || strpos($title, 'accounting') !== false)) {
        return false;
    }

    if (!$isTrustAdmin && ((isset($item['parent_title']) && $item['parent_title'] === 'TrustAdmin') || !empty($item['restricted']))) {
        return false;
    }

    if (empty($item['allowed_roles'])) {
        return true;
    }

    return in_array($activeRole, $item['allowed_roles'], true);
});

$currentPage = basename($_SERVER['PHP_SELF']);
?>

<aside class="sidebar">
    <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.3rem;">
        <div id="os-live-clock" class="os-clock"></div>
        <span style="font-size: 0.7rem; color: var(--accent-color, #38bdf8); font-family: monospace;">
            <?= htmlspecialchars($config['system']['lab_id'] ?? 'LAB_01') ?>
        </span>
    </div>

    <div class="brand">
        <span><?= htmlspecialchars($appName) ?></span>
        <span class="version-badge">v<?= htmlspecialchars($appVersion) ?></span>
    </div>

    <div style="background: rgba(255,255,255,0.05); border: 1px solid rgba(255,255,255,0.1); border-radius: 4px; padding: 0.3rem 0.5rem; margin-bottom: 0.6rem; font-size: 0.72rem; font-family: monospace; color: var(--text-muted, #94a3b8);">
        ROLE: <strong style="color: var(--accent-color, #38bdf8);"><?= strtoupper(str_replace('_', ' ', $activeRole)) ?></strong>
    </div>

    <div class="blockchain-status-badge">
        <div class="timestamp-label">&#9201; Sync: <?= htmlspecialchars($lastSyncTimestamp) ?></div>
        <a href="https://github.com/PMR-Pubclications/Trust-Main/blob/main/asset%2Fjava%2FballisticVideoAnalysis%2Fsrc%2FReportPackageService%26HTTP-Publisher.java"
           target="_blank" rel="noopener noreferrer" class="blockchain-link">
            &#9939; Blockchain Publisher Ledger &rarr;
        </a>
    </div>

    <!-- Strictly Isolated Administrative Buttons -->
    <?php if ($isTrustAdmin): ?>
        <div class="nav-group">
            <div class="nav-group-title">TRUST-ADMIN ACCOUNTING</div>
            <nav class="nav-links">
                <a href="<?= htmlspecialchars($trustAdminDashboardUrl) ?>"
                   class="nav-link accounting-btn <?= ($currentPage === 'accounting-dashboard.php') ? 'active' : '' ?>">
                    &#128202; Accounting Dashboard
                </a>
            </nav>
        </div>
    <?php elseif ($isClientAdmin): ?>
        <div class="nav-group">
            <div class="nav-group-title">MUNICIPAL ADMINISTRATION</div>
            <nav class="nav-links">
                <a href="<?= htmlspecialchars($municipalRepoUrl) ?>"
                   target="_blank"
                   rel="noopener noreferrer"
                   class="nav-link accounting-btn">
                    &#127963; Municipal Resources Repository &rarr;
                </a>
            </nav>
        </div>
    <?php endif; ?>

    <div class="nav-group">
        <div class="nav-group-title">
            <?= $isTrustAdmin ? 'TRUST ADMIN CONSOLE' : strtoupper(str_replace('_', ' ', $activeRole)) . ' MODULES' ?>
        </div>
        <nav class="nav-links">
            <?php foreach ($userCapabilities as $cap): ?>
                <?php $isActive = ($currentPage === ($cap['url'] ?? '')); ?>
                <a href="<?= htmlspecialchars($cap['url'] ?? '#') ?>?role=<?= urlencode($activeRole) ?>"
                   class="nav-link <?= $isActive ? 'active' : '' ?>">
                    <?= $cap['icon'] ?? '' ?> <?= htmlspecialchars($cap['title'] ?? 'Module') ?>
                </a>
            <?php endforeach; ?>

            <?php if ($isTrustAdmin && !empty($accountingAssets)): ?>
                <?php foreach ($accountingAssets as $file): ?>
                    <?php if (($file['type'] ?? '') === 'file'): ?>
                        <a href="<?= htmlspecialchars($file['html_url'] ?? '#') ?>"
                           target="_blank"
                           rel="noopener noreferrer"
                           class="nav-link">
                            &#9881; <?= htmlspecialchars(pathinfo($file['name'], PATHINFO_FILENAME)) ?> &rarr;
                        </a>
                    <?php endif; ?>
                <?php endforeach; ?>
            <?php endif; ?>
        </nav>
    </div>

    <?php if (!empty($agencies)): ?>
        <div class="nav-group">
            <div class="nav-group-title">AGENCY DISPATCH ENDPOINTS</div>
            <nav class="nav-links">
                <?php foreach ($agencies as $agencyKey => $agencyData): ?>
                    <a href="<?= htmlspecialchars($agencyData['endpoint'] ?? '#') ?>"
                       target="_blank"
                       rel="noopener noreferrer"
                       class="nav-link">
                        &#128225; <?= ucfirst((string) $agencyKey) ?>
                    </a>
                <?php endforeach; ?>
            </nav>
        </div>
    <?php endif; ?>

    <div class="nav-group">
        <div class="nav-group-title">LEGAL &amp; REGULATORY</div>
        <nav class="nav-links">
            <?php if (!empty($legalAssets)): ?>
                <?php foreach ($legalAssets as $file): ?>
                    <?php if (($file['type'] ?? '') === 'file'): ?>
                        <a href="<?= htmlspecialchars($file['html_url'] ?? '#') ?>"
                           target="_blank"
                           rel="noopener noreferrer"
                           class="nav-link">
                            &#9898; <?= htmlspecialchars(pathinfo($file['name'], PATHINFO_FILENAME)) ?> &rarr;
                        </a>
                    <?php endif; ?>
                <?php endforeach; ?>
            <?php endif; ?>
        </nav>
    </div>

    <?php if ($isTrustAdmin && !empty($pdfAssets)): ?>
        <div class="nav-group">
            <div class="nav-group-title">TRUSTADMIN ASSETS (PDF)</div>
            <nav class="nav-links">
                <?php foreach ($pdfAssets as $file): ?>
                    <?php if (($file['type'] ?? '') === 'file'): ?>
                        <a href="<?= htmlspecialchars($file['html_url'] ?? '#') ?>"
                           target="_blank"
                           rel="noopener noreferrer"
                           class="nav-link">
                            &#128196; <?= htmlspecialchars(pathinfo($file['name'], PATHINFO_FILENAME)) ?> (PDF) &rarr;
                        </a>
                    <?php endif; ?>
                <?php endforeach; ?>
            </nav>
        </div>
    <?php endif; ?>
</aside>

<?php
class EcosystemScannerManager {
    private array $repositoryRegistry;
    private array $authorizedModules;
    private string $activeRole;

    public function __construct(array $repositoryRegistry, array $authorizedModules, string $activeRole = 'first_responder') {
        $this->repositoryRegistry = $repositoryRegistry;
        $this->authorizedModules = $authorizedModules;
        $this->activeRole = strtolower(trim($activeRole));
    }

    private function isModuleAuthorizedForRole(string $repoKey, string $moduleId): bool {
        $isTrustAdmin = in_array($this->activeRole, ['trustadmin', 'admin'], true);
        $isClientAdmin = !$isTrustAdmin && in_array($this->activeRole, ['municipal', 'municipals', 'municipal_contractor', 'contractor'], true);
        $normalizedId = strtolower($moduleId);

        // Hard block: only Trust-Admin can ever see Trust-Main accounting modules
        if (strpos($normalizedId, 'accounting') !== false && $repoKey !== 'municipal_resources') {
            return $isTrustAdmin;
        }

        if ($repoKey === 'municipal_resources' && strpos($normalizedId, 'accounting') !== false) {
            return $isClientAdmin;
        }

        return in_array($moduleId, $this->authorizedModules, true);
    }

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
