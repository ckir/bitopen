import { GraphQLContext } from '../context';
export declare const subscriptionResolvers: {
    Subscription: {
        signalUpdates: {
            subscribe: import("graphql-subscriptions").ResolverFn;
            resolve: (payload: any) => any;
        };
        alertUpdates: {
            subscribe: (_: any, __: any, context: GraphQLContext) => AsyncIterator<unknown, any, any>;
            resolve: (payload: any) => any;
        };
    };
};
//# sourceMappingURL=subscription.d.ts.map