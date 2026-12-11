// src/hooks/useModules.ts
/**
 * Which modules this workspace has.
 *
 * The API is the authority: a disabled module's routes answer 404 whether or not
 * this hook loaded. What the hook does is stop the app offering a door that is
 * closed, so a retail workspace does not read "Pipeline" in the sidebar, click
 * it, and land on an error.
 *
 * While the list is loading every module reads as enabled. That is the honest
 * default: the app cannot know yet, and showing a full nav for a moment is
 * better than hiding a working screen from a full-CRM workspace on a slow
 * network.
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AxiosError } from 'axios';
import { toast } from 'sonner';
import api from '@/lib/api';

export interface WorkspaceModule {
  name: string;
  label: string;
  description: string;
  enabled: boolean;
}

export interface ModuleProfile {
  name: string;
  label: string;
  description: string;
}

export interface ModulesResponse {
  modules: WorkspaceModule[];
  profiles: ModuleProfile[];
}

export const MODULES_QUERY_KEY = ['workspace-modules'];

export function useModules() {
  return useQuery({
    queryKey: MODULES_QUERY_KEY,
    queryFn: async (): Promise<ModulesResponse> => {
      const response = await api.get<ModulesResponse>('/modules');
      return response.data;
    },
    staleTime: 1000 * 60 * 5,
  });
}

/** True unless the workspace has explicitly switched this module off. */
export function useModuleEnabled(name: string): boolean {
  const { data } = useModules();
  const module = data?.modules.find((entry) => entry.name === name);
  return module ? module.enabled : true;
}

function moduleErrorMessage(error: unknown): string {
  if (error instanceof AxiosError && error.response?.data) {
    const detail = (error.response.data as { detail?: unknown }).detail;
    if (typeof detail === 'string') return detail;
  }
  if (error instanceof Error) return error.message;
  return 'Unexpected error';
}

export function useUpdateModule() {
  const queryClient = useQueryClient();

  return useMutation<ModulesResponse, Error, { module: string; enabled: boolean }>({
    mutationFn: async ({ module, enabled }) => {
      const response = await api.patch<ModulesResponse>(`/modules/${module}`, { enabled });
      return response.data;
    },
    onError: (error) => toast.error(moduleErrorMessage(error)),
    onSuccess: (data, variables) => {
      const entry = data.modules.find((m) => m.name === variables.module);
      toast.success(
        `${entry?.label ?? variables.module} is now ${variables.enabled ? 'on' : 'off'}`,
      );
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: MODULES_QUERY_KEY });
    },
  });
}

export function useApplyModuleProfile() {
  const queryClient = useQueryClient();

  return useMutation<ModulesResponse, Error, string>({
    mutationFn: async (profile) => {
      const response = await api.post<ModulesResponse>('/modules/profile', { profile });
      return response.data;
    },
    onError: (error) => toast.error(moduleErrorMessage(error)),
    onSuccess: (_data, profile) => toast.success(`Applied the ${profile} profile`),
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: MODULES_QUERY_KEY });
    },
  });
}
