import jwt from 'jsonwebtoken';
import { z } from 'zod';

export const JWTPayloadSchema = z.object({
  sub: z.string().min(1),
  roles: z.array(z.string()),
  iat: z.number().optional(),
  exp: z.number().optional(),
});

export type JWTPayload = z.infer<typeof JWTPayloadSchema>;

export interface JWTVerifierOptions {
  issuer?: string;
  audience?: string;
}

export class JWTVerifier {
  private secret: string;
  private issuer: string;
  private audience: string;

  constructor(secret: string, options: JWTVerifierOptions = {}) {
    if (!secret || Buffer.byteLength(secret, 'utf8') < 32) {
      throw new Error('JWT_SECRET must be at least 32 bytes');
    }
    this.secret = secret;
    this.issuer = options.issuer ?? process.env.JWT_ISSUER ?? 'crypto-risk-platform';
    this.audience = options.audience ?? process.env.JWT_AUDIENCE ?? 'crypto-risk-api';
  }

  verify(token: string): JWTPayload | null {
    try {
      const decoded = jwt.verify(token, this.secret, {
        algorithms: ['HS256'],
        issuer: this.issuer,
        audience: this.audience,
      });
      const parsed = JWTPayloadSchema.safeParse(decoded);
      if (!parsed.success) {
        return null;
      }
      return parsed.data;
    } catch {
      return null;
    }
  }

  generate(payload: Omit<JWTPayload, 'iat' | 'exp'>, expiresIn: string | number = '1h'): string {
    return jwt.sign(payload, this.secret, {
      algorithm: 'HS256',
      issuer: this.issuer,
      audience: this.audience,
      expiresIn: expiresIn as any,
    });
  }

  extractToken(authHeader: string | undefined): string | null {
    if (!authHeader) return null;
    const parts = authHeader.split(' ');
    if (parts.length !== 2 || parts[0] !== 'Bearer' || !parts[1]) return null;
    return parts[1];
  }
}

function isHealthQuery(body: any): boolean {
  const query = body?.query;
  if (typeof query !== 'string') return false;
  return /^\s*(query(\s+\w+)?\s*)?\{\s*health\s*\}\s*$/.test(query);
}

export function createAuthMiddleware(jwtVerifier: JWTVerifier) {
  return async (req: any, res: any, next: any) => {
    const token = jwtVerifier.extractToken(req.headers.authorization);

    if (token) {
      const payload = jwtVerifier.verify(token);
      if (payload) {
        req.user = { id: payload.sub, roles: payload.roles };
      }
    }

    if (!req.user && !isHealthQuery(req.body)) {
      return res.status(401).json({
        error: 'Unauthorized',
        code: 'UNAUTHENTICATED',
      });
    }

    next();
  };
}
