import jwt from 'jsonwebtoken';

export interface JWTPayload {
  sub: string;
  roles: string[];
  iat: number;
  exp: number;
}

export class JWTVerifier {
  private secret: string;

  constructor(secret: string) {
    this.secret = secret;
  }

  verify(token: string): JWTPayload | null {
    try {
      return jwt.verify(token, this.secret) as JWTPayload;
    } catch {
      return null;
    }
  }

  generate(payload: Omit<JWTPayload, 'iat' | 'exp'>, expiresIn: string | number = '1h'): string {
    return jwt.sign(payload, this.secret, { expiresIn: expiresIn as any });
  }

  extractToken(authHeader: string | undefined): string | null {
    if (!authHeader) return null;
    const parts = authHeader.split(' ');
    if (parts.length !== 2 || parts[0] !== 'Bearer') return null;
    return parts[1];
  }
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
    
    next();
  };
}