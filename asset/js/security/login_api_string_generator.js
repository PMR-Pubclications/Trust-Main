import crypto from "node:crypto";

/**
 * Normalizes and validates the login signals collected for an account
 * and encodes the canonical payload as Base64.
 */
export function buildEncodedLoginPayload({
  accountId,
  nfcCardId,
  fingerprintRef,
  voiceRef,
  facialOptIn = false,
  facialRef = null,
  issuedAt = new Date().toISOString(),
  nonce = crypto.randomBytes(16).toString("hex"),
}) {
  if (!accountId || !nfcCardId || !fingerprintRef || !voiceRef) {
    throw new Error("accountId, nfcCardId, fingerprintRef, and voiceRef are required.");
  }

  if (facialOptIn && !facialRef) {
    throw new Error("facialRef is required when facialOptIn is true.");
  }

  const payload = {
    version: 1,
    accountId,
    nonce,
    issuedAt,
    factors: {
      nfc: {
        tapped: true,
        cardId: nfcCardId,
      },
      fingerprint: {
        verified: true,
        ref: fingerprintRef,
      },
      voice: {
        verified: true,
        ref: voiceRef,
      },
      facialRecognition: {
        optedIn: Boolean(facialOptIn),
        verified: Boolean(facialOptIn && facialRef),
        ref: facialOptIn ? facialRef : null,
      },
    },
  };

  const canonicalJson = JSON.stringify(payload);
  const base64Payload = Buffer.from(canonicalJson, "utf8").toString("base64");

  return {
    payload,
    canonicalJson,
    base64Payload,
  };
}
