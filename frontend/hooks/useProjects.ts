"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { createProject, listProjects, updateProject, type ApiClient, type ProjectRow, type ProjectUpdate } from "@/lib/api";

import { useApi } from "./ApiProvider";
import { queryKeys } from "./queryKeys";

export function useProjects() {
  const api = useApi();
  return useQuery({ queryKey: queryKeys.projects, queryFn: ({ signal }) => listProjects(api, signal) });
}

export function useCreateProject() {
  return useProjectMutation((api, name: string) => createProject(api, name));
}

export function useUpdateProject() {
  return useProjectMutation((api, { id, changes }: { id: string; changes: ProjectUpdate }) =>
    updateProject(api, id, changes),
  );
}

// Task rows carry their project's name, so both lists refetch.
function useProjectMutation<V>(run: (api: ApiClient, vars: V) => Promise<ProjectRow>) {
  const api = useApi();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (vars: V) => run(api, vars),
    onSettled: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.projects }),
        queryClient.invalidateQueries({ queryKey: queryKeys.tasks }),
      ]),
  });
}
