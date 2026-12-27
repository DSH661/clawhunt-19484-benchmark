const TOKEN_KEY = "dispatch_token";

export function getToken(): string | null {
  return sessionStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string | null): void {
  if (token === null) sessionStorage.removeItem(TOKEN_KEY);
  else sessionStorage.setItem(TOKEN_KEY, token);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  const res = await fetch(`/api${path}`, { ...init, headers });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = body.detail ?? detail;
    } catch {
      /* ignore */
    }
    throw new Error(`${res.status}: ${detail}`);
  }
  return (await res.json()) as T;
}

export const api = {
  login: (username: string, password: string) =>
    request<{ token: string; user: { id: number; username: string } }>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  listOrders: (page = 1, pageSize = 20, status?: string) => {
    const params = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
    if (status) params.set("status", status);
    return request<OrdersPage>(`/orders?${params.toString()}`);
  },
  getOrder: (id: number) => request<Order>(`/orders/${id}`),
  createOrder: (customerName: string, lines: { product_id: number; warehouse_id: number; quantity: number }[]) =>
    request<Order>("/orders", { method: "POST", body: JSON.stringify({ customer_name: customerName, lines }) }),
  transitionOrder: (id: number, status: string) =>
    request<Order>(`/orders/${id}`, { method: "PATCH", body: JSON.stringify({ status }) }),
  updateItemQuantity: (orderId: number, itemId: number, quantity: number) =>
    request<Order>(`/orders/${orderId}/items/${itemId}`, {
      method: "PATCH",
      body: JSON.stringify({ quantity }),
    }),
  warehouses: () => request<{ warehouses: Warehouse[] }>("/warehouses"),
  dashboard: () => request<Dashboard>("/dashboard"),
};

import type { Order, OrdersPage, Warehouse, Dashboard } from "./types";
