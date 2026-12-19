"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.subscriptionResolvers = void 0;
const graphql_subscriptions_1 = require("graphql-subscriptions");
exports.subscriptionResolvers = {
    Subscription: {
        signalUpdates: {
            subscribe: (0, graphql_subscriptions_1.withFilter)((_, { curve }, context) => {
                return context.pubsub.asyncIterator(['SIGNAL_UPDATE']);
            }, (payload, { curve }) => {
                return payload.signalUpdates.curve === curve;
            }),
            resolve: (payload) => payload.signalUpdates,
        },
        alertUpdates: {
            subscribe: (_, __, context) => {
                return context.pubsub.asyncIterator(['ALERT_UPDATE']);
            },
            resolve: (payload) => payload.alertUpdates,
        },
    },
};
//# sourceMappingURL=subscription.js.map