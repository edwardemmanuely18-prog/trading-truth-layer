import { browserFetch } from "./api";

async function aurumFetch(endpoint: string) {
  const response = await browserFetch(endpoint, {
    method: "GET",
    cache: "no-store",
  });
  if (!response.ok) {
    throw new Error(`Aurum API error ${response.status}`);
  }
  return response.json();
}

export const aurumApi = {
  overview: () => aurumFetch("/api/aurum/overview"),
  users: () => aurumFetch("/api/aurum/users"),
  workspaces: () => aurumFetch("/api/aurum/workspaces"),
  claims: () => aurumFetch("/api/aurum/claims"),
};
