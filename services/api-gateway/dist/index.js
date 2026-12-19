"use strict";
var __createBinding = (this && this.__createBinding) || (Object.create ? (function(o, m, k, k2) {
    if (k2 === undefined) k2 = k;
    var desc = Object.getOwnPropertyDescriptor(m, k);
    if (!desc || ("get" in desc ? !m.__esModule : desc.writable || desc.configurable)) {
      desc = { enumerable: true, get: function() { return m[k]; } };
    }
    Object.defineProperty(o, k2, desc);
}) : (function(o, m, k, k2) {
    if (k2 === undefined) k2 = k;
    o[k2] = m[k];
}));
var __setModuleDefault = (this && this.__setModuleDefault) || (Object.create ? (function(o, v) {
    Object.defineProperty(o, "default", { enumerable: true, value: v });
}) : function(o, v) {
    o["default"] = v;
});
var __importStar = (this && this.__importStar) || (function () {
    var ownKeys = function(o) {
        ownKeys = Object.getOwnPropertyNames || function (o) {
            var ar = [];
            for (var k in o) if (Object.prototype.hasOwnProperty.call(o, k)) ar[ar.length] = k;
            return ar;
        };
        return ownKeys(o);
    };
    return function (mod) {
        if (mod && mod.__esModule) return mod;
        var result = {};
        if (mod != null) for (var k = ownKeys(mod), i = 0; i < k.length; i++) if (k[i] !== "default") __createBinding(result, mod, k[i]);
        __setModuleDefault(result, mod);
        return result;
    };
})();
var __importDefault = (this && this.__importDefault) || function (mod) {
    return (mod && mod.__esModule) ? mod : { "default": mod };
};
Object.defineProperty(exports, "__esModule", { value: true });
const server_1 = require("@apollo/server");
const express4_1 = require("@apollo/server/express4");
const drainHttpServer_1 = require("@apollo/server/plugin/drainHttpServer");
const schema_1 = require("@graphql-tools/schema");
const ws_1 = require("ws");
const ws_2 = require("graphql-ws/lib/use/ws");
const express_1 = __importDefault(require("express"));
const http_1 = __importDefault(require("http"));
const pino_1 = __importDefault(require("pino"));
const schema_2 = require("./schema");
const resolvers_1 = require("./resolvers");
const context_1 = require("./context");
const jwt_1 = require("./auth/jwt");
const rate_limiter_1 = require("./auth/rate-limiter");
const logger = (0, pino_1.default)({ level: process.env.LOG_LEVEL || 'info' });
async function startServer() {
    const app = (0, express_1.default)();
    const httpServer = http_1.default.createServer(app);
    // Create executable schema
    const executableSchema = (0, schema_1.makeExecutableSchema)({
        typeDefs: schema_2.schema,
        resolvers: (0, resolvers_1.createResolvers)(),
    });
    // Create WebSocket server for subscriptions
    const wsServer = new ws_1.WebSocketServer({
        server: httpServer,
        path: '/graphql',
    });
    const serverCleanup = (0, ws_2.useServer)({
        schema: executableSchema,
        context: async (ctx) => {
            return (0, context_1.createContext)(ctx);
        },
    }, wsServer);
    // Create Apollo Server
    const server = new server_1.ApolloServer({
        schema: executableSchema,
        plugins: [
            (0, drainHttpServer_1.ApolloServerPluginDrainHttpServer)({ httpServer }),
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
    const jwtVerifier = (await Promise.resolve().then(() => __importStar(require('./auth/jwt')))).JWTVerifier;
    const authMiddleware = (0, jwt_1.createAuthMiddleware)(new jwtVerifier(process.env.JWT_SECRET || 'secret'));
    // Rate limiting middleware
    const { RateLimiter } = await Promise.resolve().then(() => __importStar(require('./auth/rate-limiter')));
    const redis = await Promise.resolve().then(() => __importStar(require('ioredis')));
    const rateLimiter = new RateLimiter(new redis.default(process.env.REDIS_URL || 'redis://localhost:6379'), 100, 60000);
    const rateLimitMiddleware = (0, rate_limiter_1.createRateLimitMiddleware)(rateLimiter);
    // Apply middleware
    app.use('/graphql', express_1.default.json(), authMiddleware, rateLimitMiddleware, (0, express4_1.expressMiddleware)(server, {
        context: async ({ req }) => (0, context_1.createContext)(req),
    }));
    // Health check endpoint (no auth/rate limit)
    app.get('/health', (req, res) => {
        res.json({ status: 'ok', timestamp: new Date().toISOString() });
    });
    // Ready check endpoint
    app.get('/ready', (req, res) => {
        res.json({ ready: true });
    });
    const port = process.env.PORT || 8080;
    await new Promise((resolve) => {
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
        await (0, context_1.destroyContext)({});
        httpServer.close();
        process.exit(0);
    });
}
startServer().catch((err) => {
    logger.error({ err }, 'Failed to start server');
    process.exit(1);
});
//# sourceMappingURL=index.js.map