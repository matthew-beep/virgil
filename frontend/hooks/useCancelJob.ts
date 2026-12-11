"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";

import { cancelJob } from "@/lib/api";

import { useApi } from "./ApiProvider";
import { queryKeys } from "./queryKeys";

// Cancel a running job (POST /api/jobs/{id}/cancel) and invalidate its timeline
// so open job/details views reflect the stopped state promptly.
export function useCancelJob() {
  const api = useApi();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (jobId: string) => cancelJob(api, jobId),
    onSettled: (_, __, jobId) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.timeline(jobId) });
    },
  });
}
