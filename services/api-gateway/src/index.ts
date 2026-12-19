import { ApolloServer } from '@apollo/server';
import { expressMiddleware } from '@as-integrations/express5';
import { ApolloServerPluginDrainHttpServer } from '@apollo/server/plugin/drainHttpServer';
import { makeExecutableSchema } from '@graphql-tools/schema';
import cors from 'cors';
import depthLimit from 'graphql-depth-limit';
import { WebSocketServer } from 'ws';
import { useServer } from 'graphql-ws/lib/use/ws';
import express from 'express';
import helmet from 'helmet';
import http from 'http';
import pino from 'pino';
import { schema } from './schema';
import { createResolvers } from './resolvers';
import { GraphQLContext } from './context';
import { AppDeps, createDeps, buildContext, closeDeps } from './deps';
import { createAuthMiddleware } from './auth/jwt';
import { createRateLimitMiddleware } from './auth/rate-limiter';

const logger = pino({ level: process.env.LOG_LEVEL || 'info' });

export function getAllowedOrigins(): string[] {
  if (process.env.ALLOWED_ORIGINS) {
    return process.env.ALLOWED_ORIGINS.split(',').map((s) => s.trim());
  }
  return ['http://localhost:3000'];
}

export async function createApp(deps: AppDeps): Promise<{
  app: express.Express;
  httpServer: http.Server;
  server: ApolloServer<GraphQLContext>;
  wsServer: WebSocketServer;
}> {
  const app = express();
  app.set('trust proxy', 1);

  const allowedOrigins = getAllowedOrigins();
  app.use(helmet());
  app.use(
    cors({
      origin: allowedOrigins,
      credentials: true,
    })
  );

  const httpServer = http.createServer(app);

  const executableSchema = makeExecutableSchema({
    typeDefs: schema,
    resolvers: createResolvers(),
  });

  const wsServer = new WebSocketServer({
    server: httpServer,
    path: '/graphql',
    maxPayload: 65536,
    verifyClient: (info, done) => {
      const origin = info.origin;
      if (!origin || allowedOrigins.includes('*') || allowedOrigins.includes(origin)) {
        done(true);
      } else {
        done(false, 403, 'Forbidden');
      }
    },
  });

  const serverCleanup = useServer(
    {
      schema: executableSchema,
      onConnect: async (ctx: any) => {
        const authHeader =
          ctx.connectionParams?.Authorization ?? ctx.connectionParams?.authorization;
        const token = deps.jwtVerifier.extractToken(
          typeof authHeader === 'string' ? authHeader : undefined
        );
        if (!token) {
          throw new Error('Unauthorized');
        }
        const payload = deps.jwtVerifier.verify(token);
        if (!payload) {
          throw new Error('Unauthorized');
        }
        ctx.extra.user = { id: payload.sub, roles: payload.roles };
      },
      context: async (ctx: any) => {
        return buildContext(deps, ctx.extra?.user ?? ctx.extra?.request?.user ?? ctx.user);
      },
    },
    wsServer
  );

  const server = new ApolloServer<GraphQLContext>({
    schema: executableSchema,
    validationRules: [depthLimit(7)],
    introspection: process.env.NODE_ENV !== 'production',
    formatError: (formattedError) => {
      const code = formattedError.extensions?.code;
      if (!code || code === 'INTERNAL_SERVER_ERROR') {
        return {
          message: 'Internal server error',
          extensions: { code: 'INTERNAL_SERVER_ERROR' },
        };
      }
      return {
        message: formattedError.message,
        locations: formattedError.locations,
        path: formattedError.path,
        extensions: { code },
      };
    },
    plugins: [
      ApolloServerPluginDrainHttpServer({ httpServer }),
      {
        async serverWillStart() {
          return {
            async drainServer() {
              await serverCleanup.dispose();
            },
          };
        },
      },
    ],
  });

  await server.start();

  const authMiddleware = createAuthMiddleware(deps.jwtVerifier);
  const rateLimitMiddleware = createRateLimitMiddleware(deps.rateLimiter);

  app.use(
    '/graphql',
    express.json({ limit: '256kb' }),
    authMiddleware,
    rateLimitMiddleware,
    expressMiddleware(server, {
      context: async ({ req }: { req: any }) => buildContext(deps, req.user),
    })
  );

  app.get('/health', (_req, res) => {
    res.json({ status: 'ok', timestamp: new Date().toISOString() });
  });

  app.get('/ready', (_req, res) => {
    res.json({ ready: true });
  });

  return { app, httpServer, server, wsServer };
}

async function startServer() {
  const deps = createDeps();
  const { httpServer, server } = await createApp(deps);

  const port = process.env.PORT || 8080;

  await new Promise<void>((resolve) => {
    httpServer.listen({ port }, () => {
      logger.info(`🚀 Server ready at http://localhost:${port}/graphql`);
      logger.info(`📡 Subscriptions ready at ws://localhost:${port}/graphql`);
      resolve();
    });
  });

  process.on('SIGTERM', async () => {
    logger.info('SIGTERM received, shutting down...');
    await server.stop();
    await closeDeps(deps);
    httpServer.close();
    process.exit(0);
  });
}

if (require.main === module) {
  startServer().catch((err) => {
    logger.error({ err }, 'Failed to start server');
    process.exit(1);
  });
}
