"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  createSigningKey,
  getSigningKey,
  revokeSigningKey,
  signFile,
} from "@/lib/api/signing";
import type { SignDocumentInput } from "@/lib/api/types";

const root = ["signing"] as const;

export const signingKeys = {
  all: root,
  status: [...root, "key"] as const,
};

export function useSigningKeyStatus() {
  return useQuery({
    queryKey: signingKeys.status,
    queryFn: getSigningKey,
    staleTime: 10_000,
  });
}

function invalidateAll(client: ReturnType<typeof useQueryClient>) {
  return Promise.all([
    client.invalidateQueries({ queryKey: signingKeys.status }),
    client.invalidateQueries({ queryKey: ["patients"] }),
  ]);
}

export function useCreateSigningKey() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (pin: string) => createSigningKey(pin),
    onSuccess: () => invalidateAll(client),
  });
}

export function useRevokeSigningKey() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (secret: { pin?: string; password?: string }) =>
      revokeSigningKey(secret),
    onSuccess: () => invalidateAll(client),
  });
}

export function useSignFile() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ fileId, input }: { fileId: string; input: SignDocumentInput }) =>
      signFile(fileId, input),
    onSuccess: () => invalidateAll(client),
  });
}
