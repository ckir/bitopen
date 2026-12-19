"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.queryResolvers = void 0;
exports.queryResolvers = {
    Query: {
        health: () => 'ok',
        latestSignal: async (_, { curve }, context) => {
            // Rate limiting
            const rateLimit = await context.rateLimiter.check(`signal:${curve}`);
            if (!rateLimit.allowed) {
                throw new Error('Rate limit exceeded');
            }
            return context.grpcClients.signalService.getLatestSignal(curve);
        },
        signalHistory: async (_, { curve, limit = 50, before }, context) => {
            const rateLimit = await context.rateLimiter.check(`signal_history:${curve}`);
            if (!rateLimit.allowed) {
                throw new Error('Rate limit exceeded');
            }
            return context.grpcClients.signalService.getSignalHistory(curve, limit, before);
        },
        backtestResults: async (_, { strategyId }, context) => {
            return context.grpcClients.backtestService.getResults(strategyId);
        },
        portfolioOptimization: async (_, { input }, context) => {
            return context.grpcClients.portfolioService.optimize(input);
        },
        derivativePrice: async (_, { input }, context) => {
            return context.grpcClients.derivativeService.price(input);
        },
    },
};
//# sourceMappingURL=query.js.map