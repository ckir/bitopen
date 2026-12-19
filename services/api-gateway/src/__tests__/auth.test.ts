import http from 'http';
import jwt from 'jsonwebtoken';
import WebSocket from 'ws';
import { JWTVerifier, createAuthMiddleware } from '../auth/jwt';
import { createDeps } from '../deps';
import { createApp } from '../index';
import { createTestServer, executeQuery, createMockContext } from './test-utils';

const VALID_SECRET = 'a-very-secure-secret-key-at-least-32-bytes!';

describe('AuthN & JWT', () => {
  it('throws on startup when JWT_SECRET is missing or < 32 bytes', () => {
    expect(() => new JWTVerifier('')).toThrow(/32 bytes/);
    expect(() => new JWTVerifier('short-secret')).toThrow(/32 bytes/);
    expect(() => createDeps({} as NodeJS.ProcessEnv)).toThrow(/JWT_SECRET/);
    expect(() => createDeps({ JWT_SECRET: 'too-short' } as NodeJS.ProcessEnv)).toThrow(/32 bytes/);
  });

  it('rejects alg: none, expired, wrong iss/aud, and missing sub tokens', () => {
    const verifier = new JWTVerifier(VALID_SECRET);

    const header = Buffer.from(JSON.stringify({ alg: 'none', typ: 'JWT' })).toString('base64url');
    const body = Buffer.from(JSON.stringify({ sub: 'u1', roles: ['admin'] })).toString('base64url');
    expect(verifier.verify(`${header}.${body}.`)).toBeNull();

    const expired = jwt.sign({ sub: 'u1', roles: ['admin'] }, VALID_SECRET, {
      algorithm: 'HS256',
      issuer: 'crypto-risk-platform',
      audience: 'crypto-risk-api',
      expiresIn: -10,
    });
    expect(verifier.verify(expired)).toBeNull();

    const wrongIss = jwt.sign({ sub: 'u1', roles: ['admin'] }, VALID_SECRET, {
      algorithm: 'HS256',
      issuer: 'wrong-issuer',
      audience: 'crypto-risk-api',
    });
    expect(verifier.verify(wrongIss)).toBeNull();

    const wrongAud = jwt.sign({ sub: 'u1', roles: ['admin'] }, VALID_SECRET, {
      algorithm: 'HS256',
      issuer: 'crypto-risk-platform',
      audience: 'wrong-audience',
    });
    expect(verifier.verify(wrongAud)).toBeNull();

    const missingSub = jwt.sign({ roles: ['admin'] }, VALID_SECRET, {
      algorithm: 'HS256',
      issuer: 'crypto-risk-platform',
      audience: 'crypto-risk-api',
    });
    expect(verifier.verify(missingSub)).toBeNull();
  });

  it('returns 401 for unauthenticated /graphql requests except Query.health', async () => {
    const verifier = new JWTVerifier(VALID_SECRET);
    const middleware = createAuthMiddleware(verifier);

    const makeRes = () => {
      const res: any = { statusCode: 200, body: null };
      res.status = jest.fn((code: number) => {
        res.statusCode = code;
        return res;
      });
      res.json = jest.fn((payload: any) => {
        res.body = payload;
        return res;
      });
      return res;
    };

    const next = jest.fn();
    const res1 = makeRes();
    await middleware(
      { headers: {}, body: { query: '{ latestSignal(curve: "secp256k1") { signalId } }' } },
      res1,
      next
    );
    expect(res1.statusCode).toBe(401);
    expect(next).not.toHaveBeenCalled();

    const nextHealth = jest.fn();
    const resHealth = makeRes();
    await middleware({ headers: {}, body: { query: '{ health }' } }, resHealth, nextHealth);
    expect(nextHealth).toHaveBeenCalled();
  });

  it('rejects unauthenticated latestSignal and viewer calling runBacktest with FORBIDDEN', async () => {
    const server = await createTestServer();
    try {
      const unauthRes: any = await executeQuery(
        server,
        'query { latestSignal(curve: "secp256k1") { signalId } }',
        undefined,
        createMockContext(null)
      );
      expect(unauthRes.body.singleResult.errors[0].extensions.code).toBe('UNAUTHENTICATED');

      const viewerRes: any = await executeQuery(
        server,
        'mutation { runBacktest(input: { strategyId: "s1", startDate: "2024-01-01T00:00:00Z", endDate: "2024-02-01T00:00:00Z", initialCapital: 10000 }) }',
        undefined,
        createMockContext({ id: 'viewer-1', roles: ['viewer'] })
      );
      expect(viewerRes.body.singleResult.errors[0].extensions.code).toBe('FORBIDDEN');
    } finally {
      await server.stop();
    }
  });

  it('rejects WebSocket connection_init without a valid token', async () => {
    const mockCtx = createMockContext();
    const deps: any = {
      ...mockCtx,
      jwtVerifier: new JWTVerifier(VALID_SECRET),
    };
    const { httpServer, server } = await createApp(deps);

    await new Promise<void>((resolve) => httpServer.listen(0, resolve));
    const port = (httpServer.address() as any).port;

    try {
      const closeCode = await new Promise<number>((resolve, reject) => {
        const ws = new WebSocket(`ws://127.0.0.1:${port}/graphql`, 'graphql-transport-ws');
        ws.on('open', () => {
          ws.send(JSON.stringify({ type: 'connection_init', payload: {} }));
        });
        ws.on('close', (code) => resolve(code));
        ws.on('error', reject);
      });
      expect(closeCode).toBeGreaterThanOrEqual(4000);
    } finally {
      await server.stop();
      await new Promise<void>((resolve) => httpServer.close(() => resolve()));
    }
  });
});
