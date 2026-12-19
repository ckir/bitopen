import { ApolloServer } from '@apollo/server';
import { expressMiddleware } from '@apollo/server/express4';
import { ApolloServerPluginDrainHttpServer } from '@apollo/server/plugin/drainHttpServer';
import { makeExecutableSchema } from '@graphql-tools/schema';
import { WebSocketServer } from 'ws';
import { useServer } from 'graphql-ws/lib/use/ws';
import express from 'express';
import http from 'http';
import pino from 'pino';
import { schema } from './schema';
import { createResolvers } from './resolvers';
import { createContext, destroyContext, GraphQLContext } from './context';
import { createAuthMiddleware } from './auth/jwt';
import { createRateLimitMiddleware } from './auth/rate-limiter';

const logger = pino({ level: process.env.LOG_LEVEL || 'info' });

async function startServer() {
  const app = express();
  const httpServer = http.createServer(app);
  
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
      context: async (ctx) => {
        return createContext(ctx);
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
  const jwtVerifier = (await import('./auth/jwt')).JWTVerifier;
  const authMiddleware = createAuthMiddleware(new jwtVerifier(process.env.JWT_SECRET || 'secret'));

  // Rate limiting middleware
  const { RateLimiter } = await import('./auth/rate-limiter');
  const redis = await import('ioredis');
  const rateLimiter = new RateLimiter(new redis.default(process.env.REDIS_URL || 'redis://localhost:6379'), 100, 60000);
  const rateLimitMiddleware = createRateLimitMiddleware(rateLimiter);

  // Apply middleware
  app.use('/graphql', 
    express.json(),
    authMiddleware,
    rateLimitMiddleware,
    expressMiddleware(server, {
      context: async ({ req }: { req: any }) => createContext(req),
    }) as any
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
    await destroyContext({} as GraphQLContext);
    httpServer.close();
    process.exit(0);
  });
}

startServer().catch((err) => {
  logger.error({ err }, 'Failed to start server');
  process.exit(1);
});