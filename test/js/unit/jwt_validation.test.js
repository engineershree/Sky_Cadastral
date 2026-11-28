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

process.env.JWT_SECRET = process.env.JWT_SECRET || 'test_jwt_validation_secret_key_2026_super_secure';

// -----------------------------------------------------------------------------
// 1. JWT Algorithm explicitly restricted to HS256
// -----------------------------------------------------------------------------
test('JWT Audit 1: Algorithm "none" is strictly REJECTED', () => {
  const secret = getAuthSecret();
  const headerNone = Buffer.from(JSON.stringify({ alg: 'none', typ: 'JWT' })).toString('base64url');
  const payload = Buffer.from(JSON.stringify({
    sub: 'admin@skycadastral.in',
    role: 'admin',
    exp: Math.floor(Date.now() / 1000) + 3600
  })).toString('base64url');

  const unsignedToken = `${headerNone}.${payload}.`;
  assert.strictEqual(verifyAdminToken(unsignedToken), false, 'Token with alg=none must be rejected');
});

test('JWT Audit 1b: Algorithms other than HS256 (RS256, HS384, HS512) are strictly REJECTED', () => {
  const secret = getAuthSecret();
  const unsupportedAlgs = ['RS256', 'ES256', 'HS384', 'HS512', 'none', ''];

  for (const alg of unsupportedAlgs) {
    const header = Buffer.from(JSON.stringify({ alg, typ: 'JWT' })).toString('base64url');
    const payload = Buffer.from(JSON.stringify({
      sub: 'admin@skycadastral.in',
      role: 'admin',
      exp: Math.floor(Date.now() / 1000) + 3600
    })).toString('base64url');

    const sig = crypto.createHmac('sha256', secret).update(`${header}.${payload}`).digest('base64url');
    const token = `${header}.${payload}.${sig}`;
    assert.strictEqual(verifyAdminToken(token), false, `Token with alg=${alg} must be rejected`);
  }
});

// -----------------------------------------------------------------------------
// 2. JWT Header parsed and validated
// -----------------------------------------------------------------------------
test('JWT Audit 2: Corrupted or invalid JSON header is rejected safely', () => {
  const secret = getAuthSecret();
  const badHeaders = [
    'not_json_string',
    Buffer.from('{ broken json ').toString('base64url'),
    Buffer.from('12345').toString('base64url'),
    Buffer.from('null').toString('base64url')
  ];

  const payload = Buffer.from(JSON.stringify({
    sub: 'admin@skycadastral.in',
    role: 'admin',
    exp: Math.floor(Date.now() / 1000) + 3600
  })).toString('base64url');

  for (const h of badHeaders) {
    const sig = crypto.createHmac('sha256', secret).update(`${h}.${payload}`).digest('base64url');
    assert.strictEqual(verifyAdminToken(`${h}.${payload}.${sig}`), false);
  }
});

// -----------------------------------------------------------------------------
// 3. Signature validated using correct server secret
// -----------------------------------------------------------------------------
test('JWT Audit 3: Token signed with incorrect secret is rejected', () => {
  const wrongSecret = 'completely_different_and_unauthorized_key_999';
  const header = Buffer.from(JSON.stringify({ alg: 'HS256', typ: 'JWT' })).toString('base64url');
  const payload = Buffer.from(JSON.stringify({
    sub: 'admin@skycadastral.in',
    role: 'admin',
    exp: Math.floor(Date.now() / 1000) + 3600
  })).toString('base64url');

  const tamperedSig = crypto.createHmac('sha256', wrongSecret).update(`${header}.${payload}`).digest('base64url');
  const tamperedToken = `${header}.${payload}.${tamperedSig}`;

  assert.strictEqual(verifyAdminToken(tamperedToken), false, 'Signature with wrong key must fail');
});

test('JWT Audit 3b: Tampered payload is rejected', () => {
  const validToken = generateAdminToken();
  const [h, p, s] = validToken.split('.');
  const decoded = JSON.parse(Buffer.from(p, 'base64url').toString('utf8'));
  decoded.name = 'Hacker Name';
  const tamperedPayload = Buffer.from(JSON.stringify(decoded)).toString('base64url');

  const tamperedToken = `${h}.${tamperedPayload}.${s}`;
  assert.strictEqual(verifyAdminToken(tamperedToken), false, 'Tampered payload must fail signature verification');
});

// -----------------------------------------------------------------------------
// 4. exp is mandatory and numeric
// -----------------------------------------------------------------------------
test('JWT Audit 4: Missing exp field is rejected', () => {
  const secret = getAuthSecret();
  const header = Buffer.from(JSON.stringify({ alg: 'HS256', typ: 'JWT' })).toString('base64url');
  const payloadNoExp = Buffer.from(JSON.stringify({
    sub: 'admin@skycadastral.in',
    role: 'admin'
    // exp omitted
  })).toString('base64url');

  const sig = crypto.createHmac('sha256', secret).update(`${header}.${payloadNoExp}`).digest('base64url');
  assert.strictEqual(verifyAdminToken(`${header}.${payloadNoExp}.${sig}`), false, 'Missing exp must be rejected');
});

test('JWT Audit 4b: Non-numeric exp (string, boolean, null, NaN, Infinity) is rejected', () => {
  const secret = getAuthSecret();
  const header = Buffer.from(JSON.stringify({ alg: 'HS256', typ: 'JWT' })).toString('base64url');
  const invalidExpValues = ['9999999999', true, null, {}, [], NaN, Infinity];

  for (const badExp of invalidExpValues) {
    const payload = Buffer.from(JSON.stringify({
      sub: 'admin@skycadastral.in',
      role: 'admin',
      exp: badExp
    })).toString('base64url');

    const sig = crypto.createHmac('sha256', secret).update(`${header}.${payload}`).digest('base64url');
    assert.strictEqual(verifyAdminToken(`${header}.${payload}.${sig}`), false, `Non-numeric exp ${badExp} must fail`);
  }
});

// -----------------------------------------------------------------------------
// 5. Expired tokens rejected
// -----------------------------------------------------------------------------
test('JWT Audit 5: Expired token (exp in the past) is strictly rejected', () => {
  const secret = getAuthSecret();
  const header = Buffer.from(JSON.stringify({ alg: 'HS256', typ: 'JWT' })).toString('base64url');
  const expiredPayload = Buffer.from(JSON.stringify({
    sub: 'admin@skycadastral.in',
    role: 'admin',
    exp: Math.floor(Date.now() / 1000) - 100 // 100 seconds ago
  })).toString('base64url');

  const sig = crypto.createHmac('sha256', secret).update(`${header}.${expiredPayload}`).digest('base64url');
  assert.strictEqual(verifyAdminToken(`${header}.${expiredPayload}.${sig}`), false, 'Expired token must fail');
});

// -----------------------------------------------------------------------------
// 6. Malformed tokens rejected safely
// -----------------------------------------------------------------------------
test('JWT Audit 6: Malformed token structures reject safely without throwing', () => {
  const malformed = [
    '',
    '   ',
    'single_string',
    'one.two.three.four.five',
    '..',
    'a.b',
    null,
    undefined,
    12345
  ];

  for (const bad of malformed) {
    assert.strictEqual(verifyAdminToken(bad), false, `Malformed token ${bad} must safely return false`);
  }
});

// -----------------------------------------------------------------------------
// 7. Administrator role validated
// -----------------------------------------------------------------------------
test('JWT Audit 7: Non-admin roles (user, surveyor, guest, missing) are rejected', () => {
  const secret = getAuthSecret();
  const header = Buffer.from(JSON.stringify({ alg: 'HS256', typ: 'JWT' })).toString('base64url');
  const roles = ['user', 'surveyor', 'guest', 'client', '', undefined];

  for (const role of roles) {
    const payload = Buffer.from(JSON.stringify({
      sub: 'someone@skycadastral.in',
      role: role,
      exp: Math.floor(Date.now() / 1000) + 3600
    })).toString('base64url');

    const sig = crypto.createHmac('sha256', secret).update(`${header}.${payload}`).digest('base64url');
    assert.strictEqual(verifyAdminToken(`${header}.${payload}.${sig}`), false, `Role "${role}" must be rejected`);
  }
});

// -----------------------------------------------------------------------------
// 8. Issuer and audience validated where configured
// -----------------------------------------------------------------------------
test('JWT Audit 8: Issuer (iss) and Audience (aud) validation', () => {
  const origIss = process.env.JWT_ISSUER;
  const origAud = process.env.JWT_AUDIENCE;

  try {
    process.env.JWT_ISSUER = 'sky-cadastral-auth-authority';
    process.env.JWT_AUDIENCE = 'sky-cadastral-portal';

    // Token generated with configured issuer/audience succeeds
    const token = generateAdminToken();
    const verified = verifyAdminToken(token);
    assert.ok(verified, 'Token with matching iss/aud must verify');
    assert.strictEqual(verified.iss, 'sky-cadastral-auth-authority');
    assert.strictEqual(verified.aud, 'sky-cadastral-portal');

    // Token with mismatched issuer fails
    const secret = getAuthSecret();
    const header = Buffer.from(JSON.stringify({ alg: 'HS256', typ: 'JWT' })).toString('base64url');
    const wrongIssPayload = Buffer.from(JSON.stringify({
      sub: 'admin@skycadastral.in',
      role: 'admin',
      iss: 'wrong-issuer',
      aud: 'sky-cadastral-portal',
      exp: Math.floor(Date.now() / 1000) + 3600
    })).toString('base64url');
    const wrongIssSig = crypto.createHmac('sha256', secret).update(`${header}.${wrongIssPayload}`).digest('base64url');
    assert.strictEqual(verifyAdminToken(`${header}.${wrongIssPayload}.${wrongIssSig}`), false, 'Mismatched iss must fail');

    // Token with mismatched audience fails
    const wrongAudPayload = Buffer.from(JSON.stringify({
      sub: 'admin@skycadastral.in',
      role: 'admin',
      iss: 'sky-cadastral-auth-authority',
      aud: 'wrong-audience',
      exp: Math.floor(Date.now() / 1000) + 3600
    })).toString('base64url');
    const wrongAudSig = crypto.createHmac('sha256', secret).update(`${header}.${wrongAudPayload}`).digest('base64url');
    assert.strictEqual(verifyAdminToken(`${header}.${wrongAudPayload}.${wrongAudSig}`), false, 'Mismatched aud must fail');
  } finally {
    process.env.JWT_ISSUER = origIss || '';
    process.env.JWT_AUDIENCE = origAud || '';
  }
});

// -----------------------------------------------------------------------------
// 9. Secret configuration fail-closed
// -----------------------------------------------------------------------------
test('JWT Audit 9: Missing server secret fails closed', () => {
  const origSecret = process.env.JWT_SECRET;
  const origAdminToken = process.env.ADMIN_TOKEN;
  const origApiKey = process.env.ADMIN_API_KEY;

  try {
    delete process.env.JWT_SECRET;
    delete process.env.ADMIN_TOKEN;
    delete process.env.ADMIN_API_KEY;

    assert.strictEqual(getAuthSecret(), null);
    assert.throws(() => generateAdminToken(), /Authentication secret not configured/);
    assert.strictEqual(verifyAdminToken('any.valid.token'), false, 'verifyAdminToken must fail closed without secret');
  } finally {
    process.env.JWT_SECRET = origSecret;
    if (origAdminToken) process.env.ADMIN_TOKEN = origAdminToken;
    if (origApiKey) process.env.ADMIN_API_KEY = origApiKey;
  }
});

// -----------------------------------------------------------------------------
// 10. No token accepted from body or query parameters
// -----------------------------------------------------------------------------
test('JWT Audit 10: Tokens in body or query are strictly ignored by verifyAdminRequest', () => {
  const token = generateAdminToken();

  const reqBodyOnly = {
    headers: {},
    body: { token: token, adminApproved: true, override: true },
    query: {}
  };
  assert.strictEqual(verifyAdminRequest(reqBodyOnly), false, 'Token in body must not grant auth');

  const reqQueryOnly = {
    headers: {},
    body: {},
    query: { token: token }
  };
  assert.strictEqual(verifyAdminRequest(reqQueryOnly), false, 'Token in query must not grant auth');
});

// -----------------------------------------------------------------------------
// 11. HttpOnly admin_session cookie is accepted
// -----------------------------------------------------------------------------
test('JWT Audit 11: Valid admin_session cookie is accepted via verifyAdminRequest', () => {
  const token = generateAdminToken();

  // Test cookie string in req.headers.cookie
  const reqCookieHeader = {
    headers: {
      cookie: `theme=dark; admin_session=${token}; lang=en`
    }
  };
  assert.strictEqual(verifyAdminRequest(reqCookieHeader), true, 'Cookie header admin_session must authenticate');
  assert.strictEqual(reqCookieHeader.adminUser.role, 'admin');

  // Test parsed req.cookies
  const reqParsedCookies = {
    headers: {},
    cookies: {
      admin_session: token
    }
  };
  assert.strictEqual(verifyAdminRequest(reqParsedCookies), true, 'req.cookies.admin_session must authenticate');
});
