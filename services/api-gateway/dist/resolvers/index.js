"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.resolvers = void 0;
exports.createResolvers = createResolvers;
const merge_1 = require("@graphql-tools/merge");
const query_1 = require("./query");
const mutation_1 = require("./mutation");
const subscription_1 = require("./subscription");
exports.resolvers = (0, merge_1.mergeResolvers)([
    query_1.queryResolvers,
    mutation_1.mutationResolvers,
    subscription_1.subscriptionResolvers,
]);
function createResolvers() {
    return exports.resolvers;
}
//# sourceMappingURL=index.js.map