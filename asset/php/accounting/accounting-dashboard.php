<?php
if (session_status() === PHP_SESSION_NONE) {
    session_start();
}

$rawRole = strtolower($_GET['role'] ?? $_SESSION['role'] ?? 'first_responder');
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
$activeRole = in_array($rawRole, $allowedRoles, true) ? $rawRole : 'first_responder';
$isTrustAdmin = in_array($activeRole, ['trustadmin', 'admin'], true);

if (!$isTrustAdmin && strpos($rawRole, 'admin') !== false) {
    $activeRole = 'first_responder';
    $isTrustAdmin = false;
}
$_SESSION['role'] = $activeRole;

$activeView = strtolower($_GET['view'] ?? 'ar');
if (!in_array($activeView, ['ar', 'ap'], true)) {
    $activeView = 'ar';
}

$dbPath = getenv('ACCOUNTING_DB_PATH') ?: (__DIR__ . '/accounting.db');
$arRows = [];
$apRows = [];
$arOpenCents = 0;
$apOpenCents = 0;

if ($isTrustAdmin && file_exists($dbPath) && class_exists('SQLite3')) {
    try {
        $db = new SQLite3($dbPath, SQLITE3_OPEN_READONLY);
        $res = $db->query(
            "SELECT id, entry_type, counterparty_name, description, amount_cents, paid_cents, status
             FROM invoices
             ORDER BY id DESC"
        );
        if ($res) {
            while ($row = $res->fetchArray(SQLITE3_ASSOC)) {
                $totalCents = (int) ($row['amount_cents'] ?? 0);
                $paidCents = (int) ($row['paid_cents'] ?? 0);
                $dueCents = max(0, $totalCents - $paidCents);
                $row['due_cents'] = $dueCents;

                if (($row['entry_type'] ?? '') === 'AR') {
                    $arOpenCents += $dueCents;
                    $arRows[] = $row;
                } elseif (($row['entry_type'] ?? '') === 'AP') {
                    $apOpenCents += $dueCents;
                    $apRows[] = $row;
                }
            }
        }
        $db->close();
    } catch (Exception $e) {
        // Keep empty sets if database is locked or initializing
    }
}

function formatMoneyFromCents(int $cents): string {
    return '$' . number_format($cents / 100, 2);
}

$includesDir = __DIR__ . '/includes';
?>
<!DOCTYPE html>
<html lang="en">
<head>
    <?php if (file_exists($includesDir . '/meta.php')) { require_once $includesDir . '/meta.php'; } ?>
    <title>Accounting Dashboard — Trust-Main</title>
    <style>
        .accounting-dashboard-wrap {
            padding: 1.5rem;
        }
        .accounting-header-row {
            display: flex;
            flex-wrap: wrap;
            justify-content: space-between;
            align-items: center;
            gap: 1rem;
            margin-bottom: 1.25rem;
        }
        .accounting-summary-strip {
            display: flex;
            flex-wrap: wrap;
            gap: 1.5rem;
            margin-bottom: 1.25rem;
            font-family: monospace;
        }
        .accounting-switcher {
            display: flex;
            gap: 0.75rem;
            margin-bottom: 1.25rem;
        }
        .accounting-tab-btn {
            padding: 0.6rem 1.15rem;
            border: 1px solid var(--accent-color, #38bdf8);
            background: rgba(56, 189, 248, 0.12);
            color: inherit;
            font-weight: 600;
            border-radius: 4px;
            cursor: pointer;
        }
        .accounting-tab-btn.active {
            background: var(--accent-color, #38bdf8);
            color: #0f172a;
        }
        .accounting-panel {
            margin-top: 0.5rem;
        }
        .accounting-table {
            width: 100%;
            border-collapse: collapse;
            margin-top: 0.75rem;
        }
        .accounting-table th,
        .accounting-table td {
            border: 1px solid rgba(148, 163, 184, 0.25);
            padding: 0.55rem 0.7rem;
            text-align: left;
        }
    </style>
</head>
<body>
    <?php if (file_exists($includesDir . '/header.php')) { require_once $includesDir . '/header.php'; } ?>

    <div class="app-layout">
        <?php if (file_exists($includesDir . '/sidebar.php')) { require_once $includesDir . '/sidebar.php'; } ?>

        <main class="main-content accounting-dashboard-wrap">
            <div class="accounting-header-row">
                <div>
                    <h1>Accounting Dashboard</h1>
                    <p>Trust-Admin software ledger for Accounts Receivable and Accounts Payable.</p>
                </div>
            </div>

            <?php if (!$isTrustAdmin): ?>
                <div class="accounting-panel">
                    <h2>Access Restricted to Trust-Admin</h2>
                    <p>This software accounting dashboard is available to Trust-Admin users. Client-side municipal and contractor administrators can open the Municipal Resources Repository from the sidebar.</p>
                </div>
            <?php else: ?>
                <div class="accounting-summary-strip">
                    <div><strong>Accounts Receivable Open:</strong> <?= htmlspecialchars(formatMoneyFromCents($arOpenCents)) ?></div>
                    <div><strong>Accounts Payable Open:</strong> <?= htmlspecialchars(formatMoneyFromCents($apOpenCents)) ?></div>
                </div>

                <div class="accounting-switcher" role="tablist" aria-label="Accounting Ledger Options">
                    <button type="button"
                            id="tab-ar"
                            class="accounting-tab-btn <?= $activeView === 'ar' ? 'active' : '' ?>"
                            onclick="setAccountingView('ar')">
                        Accounts Receivable
                    </button>
                    <button type="button"
                            id="tab-ap"
                            class="accounting-tab-btn <?= $activeView === 'ap' ? 'active' : '' ?>"
                            onclick="setAccountingView('ap')">
                        Accounts Payable
                    </button>
                </div>

                <section id="section-ar" class="accounting-panel" style="display: <?= $activeView === 'ar' ? 'block' : 'none' ?>;">
                    <h2>Accounts Receivable</h2>
                    <table class="accounting-table">
                        <thead>
                            <tr>
                                <th>ID</th>
                                <th>Counterparty</th>
                                <th>Description</th>
                                <th>Total</th>
                                <th>Balance Due</th>
                                <th>Status</th>
                            </tr>
                        </thead>
                        <tbody>
                            <?php if (empty($arRows)): ?>
                                <tr><td colspan="6">No Accounts Receivable entries found.</td></tr>
                            <?php else: ?>
                                <?php foreach ($arRows as $row): ?>
                                    <tr>
                                        <td>#<?= (int) $row['id'] ?></td>
                                        <td><?= htmlspecialchars((string) $row['counterparty_name']) ?></td>
                                        <td><?= htmlspecialchars((string) $row['description']) ?></td>
                                        <td><?= htmlspecialchars(formatMoneyFromCents((int) $row['amount_cents'])) ?></td>
                                        <td><?= htmlspecialchars(formatMoneyFromCents((int) $row['due_cents'])) ?></td>
                                        <td><?= htmlspecialchars((string) $row['status']) ?></td>
                                    </tr>
                                <?php endforeach; ?>
                            <?php endif; ?>
                        </tbody>
                    </table>
                </section>

                <section id="section-ap" class="accounting-panel" style="display: <?= $activeView === 'ap' ? 'block' : 'none' ?>;">
                    <h2>Accounts Payable</h2>
                    <table class="accounting-table">
                        <thead>
                            <tr>
                                <th>ID</th>
                                <th>Counterparty</th>
                                <th>Description</th>
                                <th>Total</th>
                                <th>Balance Due</th>
                                <th>Status</th>
                            </tr>
                        </thead>
                        <tbody>
                            <?php if (empty($apRows)): ?>
                                <tr><td colspan="6">No Accounts Payable entries found.</td></tr>
                            <?php else: ?>
                                <?php foreach ($apRows as $row): ?>
                                    <tr>
                                        <td>#<?= (int) $row['id'] ?></td>
                                        <td><?= htmlspecialchars((string) $row['counterparty_name']) ?></td>
                                        <td><?= htmlspecialchars((string) $row['description']) ?></td>
                                        <td><?= htmlspecialchars(formatMoneyFromCents((int) $row['amount_cents'])) ?></td>
                                        <td><?= htmlspecialchars(formatMoneyFromCents((int) $row['due_cents'])) ?></td>
                                        <td><?= htmlspecialchars((string) $row['status']) ?></td>
                                    </tr>
                                <?php endforeach; ?>
                            <?php endif; ?>
                        </tbody>
                    </table>
                </section>
            <?php endif; ?>
        </main>
    </div>

    <?php if (file_exists($includesDir . '/footer.php')) { require_once $includesDir . '/footer.php'; } ?>

    <script>
        function setAccountingView(viewName) {
            const showAr = viewName === 'ar';
            const arSection = document.getElementById('section-ar');
            const apSection = document.getElementById('section-ap');
            const arTab = document.getElementById('tab-ar');
            const apTab = document.getElementById('tab-ap');

            if (arSection) arSection.style.display = showAr ? 'block' : 'none';
            if (apSection) apSection.style.display = showAr ? 'none' : 'block';
            if (arTab) arTab.classList.toggle('active', showAr);
            if (apTab) apTab.classList.toggle('active', !showAr);
        }
    </script>
</body>
</html>
