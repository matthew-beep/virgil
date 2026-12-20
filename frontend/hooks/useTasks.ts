"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";

import { createTask, getTask, listTasks, updateTask, type TaskCreate, type TaskFilters, type TaskUpdate } from "@/lib/api";

import { useApi } from "./ApiProvider";
import { queryKeys } from "./queryKeys";

// The task list for the /tasks page (docs/specs/Tasks.md §5.1, step 7). Claude
// Code changes the same tasks over MCP, so the list refetches when the window
// regains focus, as every query does by default.
export function useTasks(filters: TaskFilters) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.taskList(filters),
    queryFn: ({ signal }) => listTasks(api, filters, signal),
    // Switching filters keeps the old list on screen until the new one lands.
    placeholderData: keepPreviousData,
  });
}

export function useTask(ref: string | null) {
  const api = useApi();
  return useQuery({
    queryKey: queryKeys.taskDetail(ref ?? ""),
    queryFn: ({ signal }) => getTask(api, ref!, signal),
    enabled: Boolean(ref),
  });
}

export function useCreateTask() {
  const api = useApi();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (task: TaskCreate) => createTask(api, task),
    onSettled: () => refetchTasks(queryClient),
  });
}

export function useUpdateTask() {
  const api = useApi();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ ref, changes }: { ref: string; changes: TaskUpdate }) => updateTask(api, ref, changes),
    onSettled: () => refetchTasks(queryClient),
  });
}

// Projects too: they show how many of their tasks are open.
function refetchTasks(queryClient: QueryClient) {
  return Promise.all([
    queryClient.invalidateQueries({ queryKey: queryKeys.tasks }),
    queryClient.invalidateQueries({ queryKey: queryKeys.projects }),
  ]);
}
