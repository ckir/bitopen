import { mergeResolvers } from '@graphql-tools/merge';
import { queryResolvers } from './query';
import { mutationResolvers } from './mutation';
import { subscriptionResolvers } from './subscription';

export const resolvers = mergeResolvers([
  queryResolvers,
  mutationResolvers,
  subscriptionResolvers,
]);

export function createResolvers() {
  return resolvers;
}