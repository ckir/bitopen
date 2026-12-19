import { GraphQLContext } from '../context';
export declare const queryResolvers: {
    Query: {
        health: () => string;
        latestSignal: (_: any, { curve }: {
            curve: string;
        }, context: GraphQLContext) => Promise<any>;
        signalHistory: (_: any, { curve, limit, before }: {
            curve: string;
            limit?: number;
            before?: Date;
        }, context: GraphQLContext) => Promise<any>;
        backtestResults: (_: any, { strategyId }: {
            strategyId: string;
        }, context: GraphQLContext) => Promise<any>;
        portfolioOptimization: (_: any, { input }: {
            input: any;
        }, context: GraphQLContext) => Promise<any>;
        derivativePrice: (_: any, { input }: {
            input: any;
        }, context: GraphQLContext) => Promise<any>;
    };
};
//# sourceMappingURL=query.d.ts.map