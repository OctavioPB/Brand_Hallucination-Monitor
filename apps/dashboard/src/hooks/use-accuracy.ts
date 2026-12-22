"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  getAccuracy,
  getClaims,
  getCorrections,
  getCustomPrompts,
  getIncidents,
  getSourceChecks,
} from "@/lib/api-client";

const LOADERS = {
  accuracy: getAccuracy,
  claims: getClaims,
  corrections: getCorrections,
  incidents: getIncidents,
  prompts: getCustomPrompts,
  "source-checks": getSourceChecks,
} as const;

type Resource = keyof typeof LOADERS;
type Loaded<R extends Resource> = Awaited<ReturnType<(typeof LOADERS)[R]>>;

/** Load one accuracy resource of a brand. */
export function useBrandResource<R extends Resource>(brandId: string, resource: R) {
  return useQuery({
    queryKey: ["brands", brandId, resource],
    queryFn: () => LOADERS[resource](brandId) as Promise<Loaded<R>>,
    enabled: !!brandId,
  });
}

/** Run a change, then reload everything shown about the brand. */
export function useBrandAction<TArgs, TResult>(
  brandId: string,
  action: (args: TArgs) => Promise<TResult>
) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: action,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["brands", brandId] }),
  });
}
