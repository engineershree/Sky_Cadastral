import test from 'node:test';
import assert from 'node:assert';
import crypto from 'crypto';
import {
  safeCompare,
  getAuthSecret,
  generateAdminToken,
  generateUserToken,
  verifyAdminToken,
  verifyAdminRequest
} from '../../../auth.js';

// Ensure test environment secret exists
process.env.JWT_SECRET = process.env.JWT_SECRET || 'test_suite_secure_jwt_secret_key_2026';
process.env.ADMIN_API_KEY = process.env.ADMIN_API_KEY || 'test_suite_admin_api_key_2026';

// -------------------------------------------------------------------------
// 1. AUTHENTICATION TESTS
// -------------------------------------------------------------------------
test('Security Auth: No authorization header fails verification', () => {
  assert.strictEqual(verifyAdminRequest(null), false);
  assert.strictEqual(verifyAdminRequest({}), false);
  assert.strictEqual(verifyAdminRequest({ headers: {} }), false);
});

test('Security Auth: Invalid bearer token fails verification', () => {
  assert.strictEqual(verifyAdminToken('invalid.token.structure'), false);
  assert.strictEqual(verifyAdminToken('random_garbage_string_12345'), false);
  assert.strictEqual(verifyAdminRequest({ headers: { authorization: 'Bearer invalid_garbage_token' } }), false);
});

test('Security Auth: Hardcoded demo token is strictly REJECTED (No legacy bypass)', () => {
  const legacyDemoToken = 'jwt_demo_token_sky_cadastral_2026';
  assert.strictEqual(verifyAdminToken(legacyDemoToken), false, 'Hardcoded demo token must never be accepted');
  assert.strictEqual(
    verifyAdminRequest({ headers: { authorization: `Bearer ${legacyDemoToken}` } }),
    false,
    'Header with demo token must be rejected'
  );
});

test('Security Auth: Expired JWT token is rejected', () => {
  const secret = getAuthSecret();
  assert.ok(secret, 'Secret must be available for testing');

  // Generate payload with expired timestamp (1 hour ago)
  const expiredPayload = Buffer.from(JSON.stringify({
    sub: 'admin@skycadastral.in',
    role: 'admin',
    iat: Math.floor(Date.now() / 1000) - 7200,
    exp: Math.floor(Date.now() / 1000) - 3600
  })).toString('base64url');

  const sig = crypto.createHmac('sha256', secret).update(expiredPayload).digest('base64url');
  const expiredToken = `${expiredPayload}.${sig}`;

  assert.strictEqual(verifyAdminToken(expiredToken), false, 'Expired token must be rejected');
});

test('Security Auth: Malformed JWT token is rejected', () => {
  assert.strictEqual(verifyAdminToken('header.payload.signature.extra'), false);
  assert.strictEqual(verifyAdminToken('.'), false);
  assert.strictEqual(verifyAdminToken('singlepart'), false);
  assert.strictEqual(verifyAdminToken('badbase64!@#.badbase64!@#'), false);
});

test('Security Auth: Incorrect admin token / API key is rejected', () => {
  assert.strictEqual(verifyAdminToken('wrong_api_key_attempt_9999'), false);
  assert.strictEqual(
    verifyAdminRequest({ headers: { 'x-admin-token': 'wrong_admin_token' } }),
    false
  );
  assert.strictEqual(
    verifyAdminRequest({ headers: { 'x-api-key': 'wrong_api_key' } }),
    false
  );
});

test('Security Auth: Empty token or whitespace-only token is rejected', () => {
  assert.strictEqual(verifyAdminToken(''), false);
  assert.strictEqual(verifyAdminToken('   '), false);
  assert.strictEqual(verifyAdminToken(null), false);
  assert.strictEqual(verifyAdminToken(undefined), false);
  assert.strictEqual(verifyAdminRequest({ headers: { authorization: 'Bearer ' } }), false);
});

test('Security Auth: Token in unsupported locations (body/query) is ignored by verifyAdminRequest', () => {
  const adminToken = generateAdminToken();
  const mockReq = {
    headers: {},
    body: { token: adminToken, adminApproved: true, override: true },
    query: { token: adminToken }
  };
  assert.strictEqual(verifyAdminRequest(mockReq), false, 'Tokens in body/query must not grant authorization');
});

test('Security Auth: Valid authenticated administrator succeeds', () => {
  const adminToken = generateAdminToken({ email: 'admin@skycadastral.in', name: 'Akash Kamble' });
  const verified = verifyAdminToken(adminToken);
  assert.ok(verified, 'Admin token must verify');
  assert.strictEqual(verified.role, 'admin');

  const req = { headers: { authorization: `Bearer ${adminToken}` } };
  assert.strictEqual(verifyAdminRequest(req), true);
  assert.strictEqual(req.adminUser.role, 'admin');
});

test('Security Auth: Valid authenticated non-administrator (role: user) is REJECTED', () => {
  const userToken = generateUserToken({ email: 'client@skycadastral.in', name: 'Public Client' }, 'user');
  const verified = verifyAdminToken(userToken);
  assert.strictEqual(verified, false, 'Non-admin user role must be rejected for admin operations');

  const req = { headers: { authorization: `Bearer ${userToken}` } };
  assert.strictEqual(verifyAdminRequest(req), false, 'Non-admin request must not verify as admin');
});

test('Security Auth: Missing server secret causes fail-closed rejection', () => {
  const origJwtSecret = process.env.JWT_SECRET;
  const origAdminToken = process.env.ADMIN_TOKEN;
  const origAdminApiKey = process.env.ADMIN_API_KEY;

  try {
    delete process.env.JWT_SECRET;
    delete process.env.ADMIN_TOKEN;
    delete process.env.ADMIN_API_KEY;

    assert.strictEqual(getAuthSecret(), null, 'Must be null when no secret configured');
    assert.strictEqual(verifyAdminToken('any_test_token'), false, 'Must fail closed without secret');
    assert.throws(
      () => generateAdminToken(),
      /not configured/i,
      'Must throw if attempting to generate token without secret'
    );
  } finally {
    process.env.JWT_SECRET = origJwtSecret;
    if (origAdminToken) process.env.ADMIN_TOKEN = origAdminToken;
    if (origAdminApiKey) process.env.ADMIN_API_KEY = origAdminApiKey;
  }
});

test('Security Auth: Constant-time comparison safeCompare protects against timing attacks', () => {
  assert.strictEqual(safeCompare('exact_match_secret_123', 'exact_match_secret_123'), true);
  assert.strictEqual(safeCompare('exact_match_secret_123', 'wrong_secret_456'), false);
  assert.strictEqual(safeCompare('short', 'much_longer_string_here_to_test_length_differences'), false);
  assert.strictEqual(safeCompare('', 'test'), false);
  assert.strictEqual(safeCompare(null, 'test'), false);
  assert.strictEqual(safeCompare(undefined, undefined), false);
});
