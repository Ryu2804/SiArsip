"use client";

import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import {
  approveShareRequest,
  createShareRequest,
  listIncomingShares,
  listOutgoingShares,
  listShareGrantLogs,
  rejectShareRequest,
  reissueShareToken,
  revokeShareGrant,
  unlockShareGrant,
} from "@/lib/api/shares";
import type {
  ShareApproveInput,
  ShareRequestInput,
  ShareUnlockResult,
} from "@/lib/api/types";

const root = ["shares"] as const;

export const shareKeys = {
  all: root,
  incoming: (page: number, size: number) => [...root, "incoming", page, size] as const,
  outgoing: (page: number, size: number) => [...root, "outgoing", page, size] as const,
  logs: (grantId: string, page: number, size: number) =>
    [...root, "logs", grantId, page, size] as const,
};

export function useIncomingShares(page: number, size: number) {
  return useQuery({
    queryKey: shareKeys.incoming(page, size),
    queryFn: ({ signal }) => listIncomingShares(page, size, signal),
    placeholderData: keepPreviousData,
  });
}

export function useOutgoingShares(page: number, size: number) {
  return useQuery({
    queryKey: shareKeys.outgoing(page, size),
    queryFn: ({ signal }) => listOutgoingShares(page, size, signal),
    placeholderData: keepPreviousData,
  });
}

function invalidateLists(queryClient: ReturnType<typeof useQueryClient>) {
  return Promise.all([
    queryClient.invalidateQueries({ queryKey: [...root, "incoming"] }),
    queryClient.invalidateQueries({ queryKey: [...root, "outgoing"] }),
  ]);
}

export function useCreateShareRequest() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: ShareRequestInput) => createShareRequest(input),
    onSuccess: () => invalidateLists(queryClient),
  });
}

export function useApproveShareRequest(requestId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: ShareApproveInput) => approveShareRequest(requestId, input),
    onSuccess: () => invalidateLists(queryClient),
  });
}

export function useRejectShareRequest() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (requestId: string) => rejectShareRequest(requestId),
    onSuccess: () => invalidateLists(queryClient),
  });
}

export function useRevokeShareGrant() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (grantId: string) => revokeShareGrant(grantId),
    onSuccess: () => invalidateLists(queryClient),
  });
}

export function useReissueShareToken() {
  return useMutation({
    mutationFn: (grantId: string) => reissueShareToken(grantId),
  });
}

export function useUnlockShare() {
  return useMutation<
    ShareUnlockResult,
    Error,
    { grantId: string; shareKey: string }
  >({
    mutationFn: ({ grantId, shareKey }) => unlockShareGrant(grantId, shareKey),
  });
}

export function useShareGrantLogs(grantId: string | null, page: number, size: number) {
  return useQuery({
    queryKey: shareKeys.logs(grantId ?? "none", page, size),
    queryFn: ({ signal }) => {
      if (!grantId) throw new Error("Grant id tidak tersedia.");
      return listShareGrantLogs(grantId, page, size, signal);
    },
    enabled: Boolean(grantId),
  });
}
