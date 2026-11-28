import crypto from 'crypto';

/**
 * Constant-time string comparison preventing timing attacks.
 * Uses SHA-256 digests so both buffers are guaranteed to be 32 bytes,
 * preventing timing leaks from string length differences.
 */
export function safeCompare(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string' || !a || !b) return false;
  try {
    const bufA = crypto.createHash('sha256').update(a).digest();
    const bufB = crypto.createHash('sha256').update(b).digest();
    return crypto.timingSafeEqual(bufA, bufB);
  } catch (_) {
    return false;
  }
}

/**
 * Returns the active server-side authentication secret.
 * Fail-closed: returns null if no environment secret is configured.
 */
export function getAuthSecret() {
  return process.env.JWT_SECRET || process.env.ADMIN_TOKEN || process.env.ADMIN_API_KEY || null;
}

/**
 * Generates a signed RFC 7519 compliant admin session JWT token.
 * Header: { "alg": "HS256", "typ": "JWT" }
 */
export function generateAdminToken(user = {}) {
  const secret = getAuthSecret();
  if (!secret) {
    throw new Error('Authentication secret not configured on server');
  }

  const headerB64 = Buffer.from(JSON.stringify({
    alg: 'HS256',
    typ: 'JWT'
  })).toString('base64url');

  const now = Math.floor(Date.now() / 1000);
  const payloadObj = {
    sub: user.email || 'admin@skycadastral.in',
    name: user.name || 'Akash Kamble',
    role: 'admin',
    iat: now,
    exp: now + (24 * 60 * 60) // 24 hours validity
  };

  if (process.env.JWT_ISSUER) payloadObj.iss = process.env.JWT_ISSUER;
  if (process.env.JWT_AUDIENCE) payloadObj.aud = process.env.JWT_AUDIENCE;

  const payloadB64 = Buffer.from(JSON.stringify(payloadObj)).toString('base64url');
  const signature = crypto.createHmac('sha256', secret).update(`${headerB64}.${payloadB64}`).digest('base64url');
  return `${headerB64}.${payloadB64}.${signature}`;
}

/**
 * Generates a signed non-admin user session token for role testing.
 */
export function generateUserToken(user = {}, role = 'user') {
  const secret = getAuthSecret();
  if (!secret) {
    throw new Error('Authentication secret not configured on server');
  }

  const headerB64 = Buffer.from(JSON.stringify({
    alg: 'HS256',
    typ: 'JWT'
  })).toString('base64url');

  const now = Math.floor(Date.now() / 1000);
  const payloadObj = {
    sub: user.email || 'user@skycadastral.in',
    name: user.name || 'Standard Client',
    role: role,
    iat: now,
    exp: now + (24 * 60 * 60)
  };

  if (process.env.JWT_ISSUER) payloadObj.iss = process.env.JWT_ISSUER;
  if (process.env.JWT_AUDIENCE) payloadObj.aud = process.env.JWT_AUDIENCE;

  const payloadB64 = Buffer.from(JSON.stringify(payloadObj)).toString('base64url');
  const signature = crypto.createHmac('sha256', secret).update(`${headerB64}.${payloadB64}`).digest('base64url');
  return `${headerB64}.${payloadB64}.${signature}`;
}

/**
 * Verifies a token string against the server secret and checks administrator role.
 * - Algorithm strictly restricted to HS256.
 * - Header parsed and validated.
 * - exp is mandatory, numeric, and strictly validated.
 * - Role must be strictly 'admin'.
 * - Issuer and audience verified if configured.
 * - Constant-time comparison for all HMAC validations.
 */
export function verifyAdminToken(token) {
  if (!token || typeof token !== 'string') return false;
  const cleanToken = token.trim();
  if (!cleanToken) return false;

  const secret = getAuthSecret();
  if (!secret) return false; // Fail closed if secret missing

  // 1. Direct constant-time comparison against ADMIN_API_KEY or ADMIN_TOKEN
  if (process.env.ADMIN_API_KEY && safeCompare(cleanToken, process.env.ADMIN_API_KEY)) {
    return { sub: 'admin', role: 'admin', type: 'api_key' };
  }
  if (process.env.ADMIN_TOKEN && safeCompare(cleanToken, process.env.ADMIN_TOKEN)) {
    return { sub: 'admin', role: 'admin', type: 'admin_token' };
  }

  // 2. Standard 3-part RFC 7519 JWT validation
  const parts = cleanToken.split('.');
  if (parts.length === 3) {
    const [headerB64, payloadB64, sig] = parts;
    if (!headerB64 || !payloadB64 || !sig) return false;

    // Validate Header
    let header;
    try {
      header = JSON.parse(Buffer.from(headerB64, 'base64url').toString('utf8'));
    } catch (_) {
      return false;
    }

    // Explicitly restrict algorithm to HS256 (reject 'none', 'HS384', 'RS256', etc.)
    if (!header || typeof header !== 'object' || header.alg !== 'HS256') {
      return false;
    }

    // Verify HMAC-SHA256 signature using constant-time comparison
    const expectedSig = crypto.createHmac('sha256', secret).update(`${headerB64}.${payloadB64}`).digest('base64url');
    if (!safeCompare(sig, expectedSig)) return false;

    // Validate Payload
    let payload;
    try {
      payload = JSON.parse(Buffer.from(payloadB64, 'base64url').toString('utf8'));
    } catch (_) {
      return false;
    }

    if (!payload || typeof payload !== 'object') return false;

    // Administrator role validation
    if (payload.role !== 'admin') return false;

    // Mandatory and numeric exp validation
    if (typeof payload.exp !== 'number' || !Number.isFinite(payload.exp)) {
      return false;
    }
    const now = Math.floor(Date.now() / 1000);
    if (payload.exp < now) {
      return false; // Expired
    }

    // Issuer validation if configured
    if (process.env.JWT_ISSUER && payload.iss !== process.env.JWT_ISSUER) {
      return false;
    }

    // Audience validation if configured
    if (process.env.JWT_AUDIENCE && payload.aud !== process.env.JWT_AUDIENCE) {
      return false;
    }

    return payload;
  }

  // 3. Backward compatibility for legacy 2-part tokens generated in earlier tests
  if (parts.length === 2) {
    const [payloadB64, sig] = parts;
    if (!payloadB64 || !sig) return false;
    const expectedSig = crypto.createHmac('sha256', secret).update(payloadB64).digest('base64url');
    if (!safeCompare(sig, expectedSig)) return false;

    try {
      const payload = JSON.parse(Buffer.from(payloadB64, 'base64url').toString('utf8'));
      if (payload.role !== 'admin') return false;
      if (typeof payload.exp !== 'number' || !Number.isFinite(payload.exp)) return false;
      if (payload.exp < Math.floor(Date.now() / 1000)) return false;
      return payload;
    } catch (_) {
      return false;
    }
  }

  return false;
}

/**
 * Validates administrator authentication from request headers or HttpOnly cookies.
 * Strictly NEVER accepts tokens from request body or query parameters.
 */
export function verifyAdminRequest(req) {
  if (!req || !req.headers) return false;

  let token = '';

  // 1. Authorization header: Bearer <token>
  const authHeader = req.headers.authorization || req.headers['authorization'] || '';
  if (authHeader && typeof authHeader === 'string') {
    const match = authHeader.match(/^Bearer\s+(.+)$/i);
    if (match) token = match[1].trim();
  }

  // 2. Custom administrative headers
  if (!token) {
    const customHeader = req.headers['x-admin-token'] || req.headers['x-api-key'] || '';
    if (customHeader && typeof customHeader === 'string') {
      token = customHeader.trim();
    }
  }

  // 3. HttpOnly admin_session cookie
  if (!token && req.headers.cookie) {
    const cookies = req.headers.cookie.split(';');
    for (const c of cookies) {
      const [k, ...vParts] = c.trim().split('=');
      if (k === 'admin_session') {
        token = decodeURIComponent(vParts.join('=')).trim();
        break;
      }
    }
  } else if (!token && req.cookies && req.cookies.admin_session) {
    token = String(req.cookies.admin_session).trim();
  }

  if (!token) return false;

  const verified = verifyAdminToken(token);
  if (verified) {
    req.adminUser = verified;
    return true;
  }
  return false;
}

/**
 * Express middleware requiring administrator authentication.
 */
export function requireAdminAuth(req, res, next) {
  if (!verifyAdminRequest(req)) {
    return res.status(401).json({
      success: false,
      error: 'Unauthorized: Valid administrator authentication required.'
    });
  }
  next();
}
