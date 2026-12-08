<?php
/**
 * CREDITOR BILL DATA EXTRACTION & SYNC SCRIPT
 * Loads local creditor bill records from JSON.
 */

header('Content-Type: application/json');

$dbPath = __DIR__ . '/asset/json/Legacytrust/bills.json';
if (!file_exists($dbPath)) {
    echo json_encode(['success' => false, 'error' => 'Database not found']);
    exit();
}

$dbData = json_decode(file_get_contents($dbPath), true);
if (!is_array($dbData)) {
    echo json_encode(['success' => false, 'error' => 'Invalid database format']);
    exit();
}

echo json_encode([
    'success' => true,
    'message' => 'Bill data loaded successfully.'
]);
