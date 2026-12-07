import { QueryClient } from "@tanstack/react-query";

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 15_000,
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
});

export const qk = {
  service: ["service"] as const,
  projects: ["projects"] as const,
  usage: ["usage"] as const,
  appUsage: (app: string, days: number) => ["usage", app, days] as const,
  conversations: (mode: string) => ["conversations", mode] as const,
  revisions: (project: string) => ["revisions", project] as const,
  interviews: ["interviews"] as const,
  interview: (id: string) => ["interview", id] as const,
};
