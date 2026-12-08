<?php

declare(strict_types=1);

namespace BankerBot\Accounting;

use InvalidArgumentException;
use JsonException;
use RuntimeException;

final class PaymentLedger
{
    private const ALLOWED_STATUSES = [
        'completed',
        'pending',
        'skipped_insufficient_funds',
        'failed',
    ];

    private string $filePath;
    private string $botName;
    private string $ledgerVersion;
    private string $currency;

    public function __construct(
        string $filePath,
        string $botName = 'banker-bot',
        string $ledgerVersion = '1.0.0',
        string $currency = 'USD'
    ) {
        $this->filePath = $filePath;
        $this->botName = $botName;
        $this->ledgerVersion = $ledgerVersion;
        $this->currency = $currency;
    }

    /**
     * Loads and validates the ledger from disk, initializing a fresh structure if missing.
     *
     * @return array<string, mixed>
     */
    public function load(): array
    {
        if (!file_exists($this->filePath)) {
            return $this->createEmptyLedger();
        }

        $raw = file_get_contents($this->filePath);
        if ($raw === false || trim($raw) === '') {
            throw new RuntimeException("Unable to read payment ledger at: {$this->filePath}");
        }

        try {
            $data = json_decode($raw, true, 512, JSON_THROW_ON_ERROR);
        } catch (JsonException $e) {
            throw new RuntimeException("Malformed JSON in payment ledger: {$this->filePath}", 0, $e);
        }

        if (!is_array($data)) {
            throw new RuntimeException("Root JSON value must be an object in: {$this->filePath}");
        }

        $data['bot_name'] = is_string($data['bot_name'] ?? null) ? $data['bot_name'] : $this->botName;
        $data['ledger_version'] = is_string($data['ledger_version'] ?? null) ? $data['ledger_version'] : $this->ledgerVersion;
        $data['currency'] = is_string($data['currency'] ?? null) ? $data['currency'] : $this->currency;
        $data['last_updated'] = is_string($data['last_updated'] ?? null) ? $data['last_updated'] : gmdate('c');
        $data['payments'] = is_array($data['payments'] ?? null) ? $data['payments'] : [];

        return $data;
    }

    /**
     * Validates a payment entry, appends it to the ledger, and writes the JSON file atomically.
     *
     * @param array<string, mixed> $entry
     * @return array<string, mixed>
     */
    public function append(array $entry): array
    {
        $validatedEntry = $this->validateEntry($entry);
        $ledger = $this->load();

        $ledger['payments'][] = $validatedEntry;
        $ledger['last_updated'] = gmdate('c');

        $this->save($ledger);

        return $ledger;
    }

    /**
     * Checks whether a payment for a given scheduled date and payee/category already exists.
     */
    public function hasPaymentForCycle(string $scheduledDate, string $payee, ?string $status = null): bool
    {
        $ledger = $this->load();

        foreach ($ledger['payments'] as $payment) {
            if (!is_array($payment)) {
                continue;
            }

            $matchesDate = ($payment['scheduled_date'] ?? null) === $scheduledDate;
            $matchesPayee = ($payment['payee'] ?? null) === $payee;

            if (!$matchesDate || !$matchesPayee) {
                continue;
            }

            if ($status === null || ($payment['status'] ?? null) === $status) {
                return true;
            }
        }

        return false;
    }

    /**
     * Validates required fields, types, and values before writing to the ledger.
     *
     * @param array<string, mixed> $entry
     * @return array<string, mixed>
     */
    private function validateEntry(array $entry): array
    {
        foreach (['payment_id', 'payee', 'scheduled_date', 'status'] as $stringField) {
            if (!isset($entry[$stringField]) || !is_string($entry[$stringField]) || trim($entry[$stringField]) === '') {
                throw new InvalidArgumentException("Missing or invalid string field: {$stringField}");
            }
        }

        $status = (string) $entry['status'];
        if (!in_array($status, self::ALLOWED_STATUSES, true)) {
            throw new InvalidArgumentException("Unsupported payment status: {$status}");
        }

        if (!isset($entry['amount']) || (!is_int($entry['amount']) && !is_float($entry['amount']))) {
            throw new InvalidArgumentException("Payment 'amount' must be a numeric value.");
        }

        $amount = round((float) $entry['amount'], 2);
        if ($amount < 0.0) {
            throw new InvalidArgumentException("Payment 'amount' cannot be negative.");
        }

        if (!isset($entry['priority']) || !is_int($entry['priority']) || $entry['priority'] < 1 || $entry['priority'] > 10) {
            throw new InvalidArgumentException("Payment 'priority' must be an integer between 1 and 10.");
        }

        if (!isset($entry['destination_account']) || !is_array($entry['destination_account'])) {
            throw new InvalidArgumentException("Payment 'destination_account' must be an array.");
        }

        $destAccountNumber = $entry['destination_account']['account_number'] ?? null;
        if (!is_string($destAccountNumber) || trim($destAccountNumber) === '') {
            throw new InvalidArgumentException("Destination 'account_number' is required.");
        }

        $entry['amount'] = $amount;
        $entry['paid_at'] = (isset($entry['paid_at']) && is_string($entry['paid_at']) && $entry['paid_at'] !== '')
            ? $entry['paid_at']
            : gmdate('c');

        return $entry;
    }

    /**
     * Persists the full ledger array to disk as formatted JSON.
     *
     * @param array<string, mixed> $ledger
     */
    private function save(array $ledger): void
    {
        $directory = dirname($this->filePath);
        if (!is_dir($directory) && !mkdir($directory, 0755, true) && !is_dir($directory)) {
            throw new RuntimeException("Unable to create ledger directory: {$directory}");
        }

        try {
            $encoded = json_encode(
                $ledger,
                JSON_PRETTY_PRINT | JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR
            );
        } catch (JsonException $e) {
            throw new RuntimeException("Failed to encode payment ledger JSON.", 0, $e);
        }

        $bytesWritten = file_put_contents($this->filePath, $encoded . PHP_EOL, LOCK_EX);
        if ($bytesWritten === false) {
            throw new RuntimeException("Failed to write payment ledger to: {$this->filePath}");
        }
    }

    /**
     * @return array<string, mixed>
     */
    private function createEmptyLedger(): array
    {
        return [
            'bot_name' => $this->botName,
            'ledger_version' => $this->ledgerVersion,
            'currency' => $this->currency,
            'last_updated' => gmdate('c'),
            'payments' => [],
        ];
    }
}
