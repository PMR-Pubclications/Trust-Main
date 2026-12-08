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

$activeView = strtolower($_REQUEST['view'] ?? 'ar');
if (!in_array($activeView, ['ar', 'ap'], true)) {
    $activeView = 'ar';
}

$accountingDir = __DIR__ . '/asset/php/accounting';
$accountsLiableFile = $accountingDir . '/accountsLiable.php';
$syncBillsFile = $accountingDir . '/sync_creditor_bills.php';
$accountingPyFile = $accountingDir . '/accounting.py';
$dbPath = getenv('ACCOUNTING_DB_PATH') ?: (__DIR__ . '/accounting.db');

$actionNotice = '';
$actionError = '';

function runPhpBackendScript(string $scriptPath, array $postData = []): array {
    if (!file_exists($scriptPath)) {
        return ['ok' => false, 'output' => '', 'error' => 'Script not found: ' . basename($scriptPath)];
    }

    $cmd = ['php', $scriptPath];
    $descriptors = [
        0 => ['pipe', 'r'],
        1 => ['pipe', 'w'],
        2 => ['pipe', 'w']
    ];

    $env = $_ENV;
    if (!empty($postData)) {
        $env['REQUEST_METHOD'] = 'POST';
    }

    $proc = proc_open($cmd, $descriptors, $pipes, __DIR__, $env);
    if (!is_resource($proc)) {
        return ['ok' => false, 'output' => '', 'error' => 'Failed to start PHP backend process.'];
    }

    if (!empty($postData)) {
        fwrite($pipes[0], http_build_query($postData));
    }
    fclose($pipes[0]);

    $stdout = stream_get_contents($pipes[1]);
    $stderr = stream_get_contents($pipes[2]);
    fclose($pipes[1]);
    fclose($pipes[2]);
    $exitCode = proc_close($proc);

    return [
        'ok' => ($exitCode === 0),
        'output' => trim((string) $stdout),
        'error' => trim((string) $stderr)
    ];
}

function runAccountingCli(string $pyScript, array $args): array {
    if (!file_exists($pyScript)) {
        return ['ok' => false, 'output' => '', 'error' => 'accounting.py not found.'];
    }

    $cmd = array_merge(['python3', $pyScript], $args);
    $escaped = array_map('escapeshellarg', $cmd);
    $fullCmd = implode(' ', $escaped) . ' 2>&1';
    $output = shell_exec($fullCmd);

    if ($output === null) {
        return ['ok' => false, 'output' => '', 'error' => 'Failed to execute accounting.py.'];
    }

    $trimmed = trim($output);
    $failed = (stripos($trimmed, 'error') !== false || stripos($trimmed, 'traceback') !== false);
    return [
        'ok' => !$failed,
        'output' => $trimmed,
        'error' => $failed ? $trimmed : ''
    ];
}

if ($isTrustAdmin && $_SERVER['REQUEST_METHOD'] === 'POST') {
    $action = $_POST['action'] ?? '';

    if ($action === 'sync_live') {
        $syncRes = runPhpBackendScript($syncBillsFile, $_POST);
        $liableRes = runPhpBackendScript($accountsLiableFile, $_POST);

        if ($syncRes['ok'] || $liableRes['ok']) {
            $actionNotice = 'Live backend sync completed.';
        } else {
            $actionError = $syncRes['error'] ?: ($liableRes['error'] ?: 'Backend sync returned an error.');
        }
    } elseif ($action === 'pay_bill') {
        $invoiceId = (int) ($_POST['invoice_id'] ?? 0);
        $payAmount = trim((string) ($_POST['pay_amount'] ?? ''));

        if ($invoiceId <= 0) {
            $actionError = 'Invalid invoice ID for payment.';
        } else {
            $cliArgs = ['pay', '--invoice-id', (string) $invoiceId];
            if ($payAmount !== '' && is_numeric($payAmount) && (float) $payAmount > 0) {
                $cliArgs[] = '--amount';
                $cliArgs[] = (string) ((float) $payAmount);
            }

            $payRes = runAccountingCli($accountingPyFile, $cliArgs);
            if ($payRes['ok']) {
                $actionNotice = 'Payment processed via accounting.py: ' . $payRes['output'];
            } else {
                $actionError = $payRes['error'] ?: 'Payment failed in accounting.py.';
            }
        }
    }
}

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
        $actionError = $actionError ?: 'Unable to read accounting database.';
    }
}

function formatUsdCents(int $cents): string {
    return '$' . number_format($cents / 100, 2);
}

$includesDir = __DIR__ . '/includes';
?>
<!DOCTYPE html>
<html lang="en">
<head>
    <?php if (file_exists($includesDir . '/meta.php')) { require_once $includesDir . '/meta.php'; } ?>
    <title>Live Accounting Dashboard — Trust-Main</title>
    <style>
        .accounting-wrap { padding: 1.5rem; }
        .accounting-toolbar {
            display: flex;
            flex-wrap: wrap;
            justify-content: space-between;
            align-items: center;
            gap: 0.75rem;
            margin-bottom: 1.25rem;
        }
        .accounting-tabs { display: flex; gap: 0.75rem; }
        .accounting-btn {
            padding: 0.55rem 1.05rem;
            border: 1px solid var(--accent-color, #38bdf8);
            background: rgba(56, 189, 248, 0.12);
            color: inherit;
            font-weight: 600;
            border-radius: 4px;
            cursor: pointer;
        }
        .accounting-btn.active {
            background: var(--accent-color, #38bdf8);
            color: #0f172a;
        }
        .accounting-totals {
            display: flex;
            flex-wrap: wrap;
            gap: 1.5rem;
            margin-bottom: 1rem;
            font-family: monospace;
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
        .pay-inline-form {
            display: flex;
            gap: 0.4rem;
            align-items: center;
        }
        .pay-amount-input {
            width: 6.5rem;
            padding: 0.3rem 0.45rem;
        }
        .notice-ok { padding: 0.65rem 0.9rem; border-left: 4px solid #22c55e; margin-bottom: 1rem; }
        .notice-err { padding: 0.65rem 0.9rem; border-left: 4px solid #ef4444; margin-bottom: 1rem; }
    </style>
</head>
<body>
    <?php if (file_exists($includesDir . '/header.php')) { require_once $includesDir . '/header.php'; } ?>

    <div class="app-layout">
        <?php if (file_exists($includesDir . '/sidebar.php')) { require_once $includesDir . '/sidebar.php'; } ?>

        <main class="main-content accounting-wrap">
            <h1>Live Accounting Dashboard</h1>
            <p>Connected to <code>asset/php/accounting/sync_creditor_bills.php</code>, <code>accountsLiable.php</code>, and <code>accounting.py</code>.</p>

            <?php if (!$isTrustAdmin): ?>
                <section>
                    <h2>Trust-Admin Access Required</h2>
                    <p>Switch to a Trust-Admin session to view and manage live software accounting.</p>
                </section>
            <?php else: ?>
                <?php if ($actionNotice !== ''): ?>
                    <div class="notice-ok"><?= htmlspecialchars($actionNotice) ?></div>
                <?php endif; ?>
                <?php if ($actionError !== ''): ?>
                    <div class="notice-err"><?= htmlspecialchars($actionError) ?></div>
                <?php endif; ?>

                <div class="accounting-totals">
                    <div><strong>Accounts Receivable Open:</strong> <?= htmlspecialchars(formatUsdCents($arOpenCents)) ?></div>
                    <div><strong>Accounts Payable Open:</strong> <?= htmlspecialchars(formatUsdCents($apOpenCents)) ?></div>
                </div>

                <div class="accounting-toolbar">
                    <div class="accounting-tabs" role="tablist">
                        <button type="button"
                                id="tab-ar"
                                class="accounting-btn <?= $activeView === 'ar' ? 'active' : '' ?>"
                                onclick="switchView('ar')">
                            Accounts Receivable
                        </button>
                        <button type="button"
                                id="tab-ap"
                                class="accounting-btn <?= $activeView === 'ap' ? 'active' : '' ?>"
                                onclick="switchView('ap')">
                            Accounts Payable
                        </button>
                    </div>

                    <form method="post" action="accounting-dashboard.php?role=<?= urlencode($activeRole) ?>&view=<?= urlencode($activeView) ?>">
                        <input type="hidden" name="action" value="sync_live">
                        <button type="submit" class="accounting-btn">Sync Live Creditor &amp; Liability Data</button>
                    </form>
                </div>

                <section id="panel-ar" style="display: <?= $activeView === 'ar' ? 'block' : 'none' ?>;">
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
                                        <td><?= htmlspecialchars(formatUsdCents((int) $row['amount_cents'])) ?></td>
                                        <td><?= htmlspecialchars(formatUsdCents((int) $row['due_cents'])) ?></td>
                                        <td><?= htmlspecialchars((string) $row['status']) ?></td>
                                    </tr>
                                <?php endforeach; ?>
                            <?php endif; ?>
                        </tbody>
                    </table>
                </section>

                <section id="panel-ap" style="display: <?= $activeView === 'ap' ? 'block' : 'none' ?>;">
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
                                <th>Pay Bill</th>
                            </tr>
                        </thead>
                        <tbody>
                            <?php if (empty($apRows)): ?>
                                <tr><td colspan="7">No Accounts Payable entries found.</td></tr>
                            <?php else: ?>
                                <?php foreach ($apRows as $row): ?>
                                    <?php $dueCents = (int) $row['due_cents']; ?>
                                    <tr>
                                        <td>#<?= (int) $row['id'] ?></td>
                                        <td><?= htmlspecialchars((string) $row['counterparty_name']) ?></td>
                                        <td><?= htmlspecialchars((string) $row['description']) ?></td>
                                        <td><?= htmlspecialchars(formatUsdCents((int) $row['amount_cents'])) ?></td>
                                        <td><?= htmlspecialchars(formatUsdCents($dueCents)) ?></td>
                                        <td><?= htmlspecialchars((string) $row['status']) ?></td>
                                        <td>
                                            <?php if ($dueCents > 0): ?>
                                                <form method="post"
                                                      action="accounting-dashboard.php?role=<?= urlencode($activeRole) ?>&view=ap"
                                                      class="pay-inline-form">
                                                    <input type="hidden" name="action" value="pay_bill">
                                                    <input type="hidden" name="invoice_id" value="<?= (int) $row['id'] ?>">
                                                    <input type="number"
                                                           step="0.01"
                                                           min="0.01"
                                                           max="<?= number_format($dueCents / 100, 2, '.', '') ?>"
                                                           name="pay_amount"
                                                           placeholder="Full"
                                                           class="pay-amount-input">
                                                    <button type="submit" class="accounting-btn">Pay Bill</button>
                                                </form>
                                            <?php else: ?>
                                                <span>Paid</span>
                                            <?php endif; ?>
                                        </td>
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
        function switchView(viewName) {
            const isAr = viewName === 'ar';
            const panelAr = document.getElementById('panel-ar');
            const panelAp = document.getElementById('panel-ap');
            const tabAr = document.getElementById('tab-ar');
            const tabAp = document.getElementById('tab-ap');

            if (panelAr) panelAr.style.display = isAr ? 'block' : 'none';
            if (panelAp) panelAp.style.display = isAr ? 'none' : 'block';
            if (tabAr) tabAr.classList.toggle('active', isAr);
            if (tabAp) tabAp.classList.toggle('active', !isAr);
        }
    </script>
</body>
</html>
