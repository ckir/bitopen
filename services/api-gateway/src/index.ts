import { ApolloServer } from '@apollo/server';
import { expressMiddleware } from '@as-integrations/express5';
import { ApolloServerPluginDrainHttpServer } from '@apollo/server/plugin/drainHttpServer';
import { makeExecutableSchema } from '@graphql-tools/schema';
import { WebSocketServer } from 'ws';
import { useServer } from 'graphql-ws/lib/use/ws';
import express from 'express';
import http from 'http';
import pino from 'pino';
import { schema } from './schema';
import { createResolvers } from './resolvers';
import { GraphQLContext } from './context';
import { createDeps, buildContext, closeDeps } from './deps';
import { createAuthMiddleware } from './auth/jwt';
import { createRateLimitMiddleware } from './auth/rate-limiter';

const logger = pino({ level: process.env.LOG_LEVEL || 'info' });

async function startServer() {
  const app = express();
  const httpServer = http.createServer(app);
  
  const deps = createDeps();

  // Create executable schema
  const executableSchema = makeExecutableSchema({
    typeDefs: schema,
    resolvers: createResolvers(),
  });

  // Create WebSocket server for subscriptions
  const wsServer = new WebSocketServer({
    server: httpServer,
    path: '/graphql',
  });

  const serverCleanup = useServer(
    {
      schema: executableSchema,
      context: async (ctx: any) => {
        return buildContext(deps, ctx.extra?.request?.user ?? ctx.user);
      },
    },
    wsServer
  );

  // Create Apollo Server
  const server = new ApolloServer<GraphQLContext>({
    schema: executableSchema,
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

  // Auth middleware
  const authMiddleware = createAuthMiddleware(deps.jwtVerifier);

  // Rate limiting middleware
  const rateLimitMiddleware = createRateLimitMiddleware(deps.rateLimiter);

  // Apply middleware
  app.use('/graphql', 
    express.json(),
    authMiddleware,
    rateLimitMiddleware,
    expressMiddleware(server, {
      context: async ({ req }: { req: any }) => buildContext(deps, req.user),
    })
  );

  // Health check endpoint (no auth/rate limit)
  app.get('/health', (req, res) => {
    res.json({ status: 'ok', timestamp: new Date().toISOString() });
  });

  // Ready check endpoint
  app.get('/ready', (req, res) => {
    res.json({ ready: true });
  });

  const port = process.env.PORT || 8080;
  
  await new Promise<void>((resolve) => {
    httpServer.listen({ port }, () => {
      logger.info(`🚀 Server ready at http://localhost:${port}/graphql`);
      logger.info(`📡 Subscriptions ready at ws://localhost:${port}/graphql`);
      resolve();
    });
  });

  // Graceful shutdown
  process.on('SIGTERM', async () => {
    logger.info('SIGTERM received, shutting down...');
    await server.stop();
    await closeDeps(deps);
    httpServer.close();
    process.exit(0);
  });
}

startServer().catch((err) => {
  logger.error({ err }, 'Failed to start server');
  process.exit(1);
});