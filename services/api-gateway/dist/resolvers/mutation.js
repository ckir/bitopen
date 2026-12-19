"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.mutationResolvers = void 0;
exports.mutationResolvers = {
    Mutation: {
        createAlertRule: async (_, { input }, context) => {
            // Require authentication
            if (!context.user) {
                throw new Error('Authentication required');
            }
            return context.grpcClients.alertingService.createRule(input);
        },
        runBacktest: async (_, { input }, context) => {
            if (!context.user) {
                throw new Error('Authentication required');
            }
            return context.grpcClients.backtestService.runBacktest(input);
        },
        optimizePortfolio: async (_, { input }, context) => {
            if (!context.user) {
                throw new Error('Authentication required');
            }
            return context.grpcClients.portfolioService.optimize(input);
        },
    },
};
//# sourceMappingURL=mutation.js.map